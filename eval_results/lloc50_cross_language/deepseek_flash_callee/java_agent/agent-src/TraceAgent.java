
import java.io.BufferedWriter;
import java.io.FileWriter;
import java.io.IOException;
import java.lang.instrument.ClassFileTransformer;
import java.lang.instrument.IllegalClassFormatException;
import java.lang.instrument.Instrumentation;
import java.security.ProtectionDomain;
import java.util.HashMap;
import java.util.Map;

import org.objectweb.asm.ClassReader;
import org.objectweb.asm.ClassVisitor;
import org.objectweb.asm.ClassWriter;
import org.objectweb.asm.MethodVisitor;
import org.objectweb.asm.Opcodes;

public final class TraceAgent {
    public static void premain(String arguments, Instrumentation instrumentation) {
        Map<String, String> options = parse(arguments);
        String output = options.get("output");
        String prefix = options.get("prefix");
        String targetClass = options.get("targetClass");
        String targetMethod = options.get("targetMethod");
        if (output == null || prefix == null || prefix.length() == 0) {
            return;
        }
        Trace.initialize(output);
        instrumentation.addTransformer(new Transformer(prefix, targetClass, targetMethod));
    }

    private static Map<String, String> parse(String arguments) {
        Map<String, String> result = new HashMap<String, String>();
        if (arguments == null) {
            return result;
        }
        for (String part : arguments.split(",")) {
            int separator = part.indexOf('=');
            if (separator > 0) {
                result.put(part.substring(0, separator), part.substring(separator + 1));
            }
        }
        return result;
    }

    private static final class Transformer implements ClassFileTransformer {
        private final String prefix;
        private final String targetClass;
        private final String targetMethod;

        Transformer(String prefix, String targetClass, String targetMethod) {
            this.prefix = prefix;
            this.targetClass = targetClass;
            this.targetMethod = targetMethod;
        }

        @Override
        public byte[] transform(
                ClassLoader loader,
                String className,
                Class<?> classBeingRedefined,
                ProtectionDomain protectionDomain,
                byte[] classfileBuffer) throws IllegalClassFormatException {
            if (className == null || !className.startsWith(prefix)
                    || className.startsWith("jdk/")
                    || className.startsWith("java/")) {
                return null;
            }
            try {
                ClassReader reader = new ClassReader(classfileBuffer);
                ClassWriter writer = new ClassWriter(reader, ClassWriter.COMPUTE_MAXS);
                ClassVisitor visitor = new ClassVisitor(Opcodes.ASM9, writer) {
                    @Override
                    public MethodVisitor visitMethod(
                            int access, String name, String descriptor,
                            String signature, String[] exceptions) {
                        MethodVisitor delegate = super.visitMethod(
                                access, name, descriptor, signature, exceptions);
                        boolean isTarget = className.equals(targetClass)
                                && name.equals(targetMethod);

                        // This runs while the target class is being transformed, rather
                        // than when a call instruction is executed.  It is therefore the
                        // complete bytecode-level direct-call set S for the target method,
                        // including branches that the generated test does not take.
                        // Constructors are intentionally not instrumented at entry, but
                        // their invocation instructions can still be inspected here.
                        if (isTarget) {
                            return new MethodVisitor(Opcodes.ASM9, delegate) {
                                @Override
                                public void visitMethodInsn(
                                        int opcode, String owner, String calledName,
                                        String calledDescriptor, boolean isInterface) {
                                    if (owner.startsWith(prefix)
                                            && !"<init>".equals(calledName)
                                            && !"<clinit>".equals(calledName)
                                            && !"$jacocoInit".equals(calledName)
                                            && !calledName.startsWith("access$")) {
                                        Trace.recordStatic(
                                                className, name, owner, calledName, calledDescriptor);
                                    }
                                    super.visitMethodInsn(
                                            opcode, owner, calledName,
                                            calledDescriptor, isInterface);
                                }

                                @Override
                                public void visitCode() {
                                    super.visitCode();
                                    visitMethodInsn(
                                            Opcodes.INVOKESTATIC,
                                            "TraceAgent$Trace",
                                            "enterTarget",
                                            "()V",
                                            false);
                                }

                                @Override
                                public void visitInsn(int opcode) {
                                    if (opcode == Opcodes.IRETURN || opcode == Opcodes.LRETURN
                                            || opcode == Opcodes.FRETURN || opcode == Opcodes.DRETURN
                                            || opcode == Opcodes.ARETURN || opcode == Opcodes.RETURN
                                            || opcode == Opcodes.ATHROW) {
                                        visitMethodInsn(
                                                Opcodes.INVOKESTATIC,
                                                "TraceAgent$Trace",
                                                "exitTarget",
                                                "()V",
                                                false);
                                    }
                                    super.visitInsn(opcode);
                                }
                            };
                        }
                        // Injecting before invokespecial in a constructor can
                        // violate the JVM's uninitialized-this rules.
                        if ("<init>".equals(name) || "<clinit>".equals(name)
                                || (access & (Opcodes.ACC_ABSTRACT | Opcodes.ACC_NATIVE)) != 0) {
                            return delegate;
                        }
                        return new MethodVisitor(Opcodes.ASM9, delegate) {
                            @Override
                            public void visitMethodInsn(
                                    int opcode, String owner, String calledName,
                                    String calledDescriptor, boolean isInterface) {
                                super.visitMethodInsn(
                                        opcode, owner, calledName, calledDescriptor, isInterface);
                            }

                            @Override
                            public void visitCode() {
                                super.visitCode();
                                visitLdcInsn(className);
                                visitLdcInsn(name);
                                visitLdcInsn(descriptor);
                                visitMethodInsn(
                                        Opcodes.INVOKESTATIC,
                                        "TraceAgent$Trace",
                                        "record",
                                        "(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)V",
                                        false);
                            }
                        };
                    }
                };
                reader.accept(visitor, 0);
                return writer.toByteArray();
            } catch (Throwable ignored) {
                // A tracing failure must never make the generated test fail.
                return null;
            }
        }
    }

    public static final class Trace {
        private static BufferedWriter writer;
        private static final ThreadLocal<Integer> targetDepth = new ThreadLocal<Integer>() {
            @Override protected Integer initialValue() { return Integer.valueOf(0); }
        };

        static synchronized void initialize(String output) {
            try {
                writer = new BufferedWriter(new FileWriter(output, true));
            } catch (IOException ignored) {
                writer = null;
            }
        }

        public static void enterTarget() {
            targetDepth.set(Integer.valueOf(targetDepth.get().intValue() + 1));
        }

        public static void exitTarget() {
            int depth = targetDepth.get().intValue();
            targetDepth.set(Integer.valueOf(depth > 0 ? depth - 1 : 0));
        }

        public static synchronized void record(
                String calleeClass, String calleeMethod, String descriptor) {
            // Every project method has a tiny entry probe, but only calls made
            // while the requested target is active are materialised.  This
            // gives D (actually executed direct callees) without a project-wide
            // trace file or cross-test contamination.
            if (writer == null || targetDepth.get().intValue() == 0) {
                return;
            }
            StackTraceElement[] stack = Thread.currentThread().getStackTrace();
            String callerClass = null;
            String callerMethod = null;
            boolean foundCallee = false;
            for (StackTraceElement frame : stack) {
                if (frame.getClassName().equals("TraceAgent$Trace")
                        || frame.getClassName().equals("java.lang.Thread")) {
                    continue;
                }
                if (!foundCallee) {
                    foundCallee = true;
                    continue;
                }
                callerClass = frame.getClassName().replace('.', '/');
                callerMethod = frame.getMethodName();
                break;
            }
            if (callerClass == null || callerMethod == null) {
                return;
            }
            try {
                writer.write(callerClass);
                writer.write('\t');
                writer.write(callerMethod);
                writer.write('\t');
                writer.write(calleeClass);
                writer.write('\t');
                writer.write(calleeMethod);
                writer.write('\t');
                writer.write(descriptor);
                writer.newLine();
                writer.flush();
            } catch (IOException ignored) {
                // Tracing remains best effort.
            }
        }

        public static synchronized void recordStatic(
                String callerClass, String callerMethod,
                String calleeClass, String calleeMethod, String descriptor) {
            if (writer == null) {
                return;
            }
            try {
                writer.write("S\t");
                writer.write(callerClass);
                writer.write('\t');
                writer.write(callerMethod);
                writer.write('\t');
                writer.write(calleeClass);
                writer.write('\t');
                writer.write(calleeMethod);
                writer.write('\t');
                writer.write(descriptor);
                writer.newLine();
                writer.flush();
            } catch (IOException ignored) {
                // Tracing remains best effort.
            }
        }
    }
}
