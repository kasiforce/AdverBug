"""Run focused examples on unmodified method bodies extracted from repository source."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
REPO = ROOT / 'projects/graphhopper'
rows = json.loads((ROOT / 'dataset/lloc50_cross_language/java/graphhopper.json').read_text())
entry = rows[27]
path = REPO / entry['src_file']
fill = '\n'.join(path.read_text().splitlines()[entry['start_line'] - 1:entry['end_line']])
matrix_path = REPO / 'client-hc/src/main/java/com/graphhopper/api/GHMatrixAbstractRequester.java'
matrix = matrix_path.read_text()
start = matrix.index('    private static int checkArraySizes(')
check_sizes = matrix[start:matrix.index('\n    protected String buildURLNoHints', start)]
java = '''import java.util.*;
import java.nio.*;
public class EvidenceChecks {
    static class PMTilesElevationProvider {}
    static class LoggerFactory {
        static LoggerFactory getLogger(Class<?> type) { return new LoggerFactory(); }
        void warn(String message, Object... values) {}
    }
    static class JsonNode {
        final int size;
        JsonNode(int size) { this.size = size; }
        int size() { return size; }
    }
    static int checks;
    static void expect(boolean condition, String name) {
        if (!condition) throw new AssertionError(name);
        checks++;
    }
    static void illegal(Runnable operation, String name) {
        boolean caught = false;
        try { operation.run(); } catch (IllegalArgumentException expected) { caught = true; }
        expect(caught, name);
    }
    static byte[] bytes(short... samples) {
        ByteBuffer b = ByteBuffer.allocate(samples.length * 2).order(ByteOrder.LITTLE_ENDIAN);
        for (short sample : samples) b.putShort(sample);
        return b.array();
    }
    static short[] samples(byte[] data) {
        ShortBuffer b = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer();
        short[] result = new short[b.capacity()]; b.get(result); return result;
    }
''' + fill + '\n' + check_sizes + '''
    public static void main(String[] args) {
        byte[] propagation = bytes((short) 0, Short.MIN_VALUE, Short.MIN_VALUE, (short) 100);
        fillGaps(propagation, 4, 0, 0, 1);
        expect(Arrays.equals(samples(propagation), new short[]{0,0,50,100}), "sequential propagation");
        byte[] missing = bytes(Short.MIN_VALUE, Short.MIN_VALUE);
        fillGaps(missing, 2, 0, 0, 1);
        expect(Arrays.equals(samples(missing), new short[]{Short.MIN_VALUE,Short.MIN_VALUE}), "all missing remains missing");
        byte[] odd = Arrays.copyOf(bytes((short) 1, Short.MIN_VALUE, (short) 4, (short) 5), 9);
        odd[8] = 127;
        fillGaps(odd, 2, 0, 0, 1);
        expect(Arrays.equals(samples(odd), new short[]{1,3,4,5}) && odd[8] == 127, "preserve valid data and trailing byte");
        byte[] empty = new byte[0]; fillGaps(empty, 1, 0, 0, 1);
        expect(empty.length == 0, "empty tile");
        expect(checkArraySizes("weights", 0) == 0, "zero-vararg empty weights accepted");
        illegal(() -> checkArraySizes("times", 0, (JsonNode) null), "empty times rejected even with null companion");
        expect(checkArraySizes("times", 1, (JsonNode) null) == 1, "positive size with null companion");
        illegal(() -> checkArraySizes("times", 1, new JsonNode(2)), "shape mismatch");
        System.out.println(checks + " checks passed");
    }
}
'''
with tempfile.TemporaryDirectory(prefix='graphhopper-spec-evidence-') as temp:
    directory = Path(temp)
    file = directory / 'EvidenceChecks.java'
    file.write_text(java)
    subprocess.run(['javac', str(file)], check=True, capture_output=True, text=True)
    result = subprocess.run(['java', '-cp', temp, 'EvidenceChecks'], check=True,
                            capture_output=True, text=True)
    assert result.stdout.strip() == '8 checks passed', result.stdout
report = dict(passed=8, failed=0, model_api_called=False,
              scope='Extracted fillGaps and checkArraySizes bodies; logger and JsonNode.size collaborators stubbed.',
              source_sha256={str(path.relative_to(REPO)): hashlib.sha256(path.read_bytes()).hexdigest(),
                             str(matrix_path.relative_to(REPO)): hashlib.sha256(matrix_path.read_bytes()).hexdigest()},
              output=result.stdout.strip())
(Path(__file__).parent / 'semantic_checks.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
