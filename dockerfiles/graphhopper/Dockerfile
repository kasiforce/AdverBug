FROM maven:3.9.11-eclipse-temurin-25

RUN git clone https://github.com/graphhopper/graphhopper.git /testbed \
    && git -C /testbed checkout --detach df9327858e17158cb2dcf1304644100a18273fd6 \
    && git -C /testbed remote remove origin

WORKDIR /testbed
RUN mvn -B -ntp -DskipTests -Dmaven.javadoc.skip=true install

CMD ["mvn", "-B", "-ntp", "test"]
