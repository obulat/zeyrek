# Zemberek 0.17.1 and a small program that writes its analyses for the benchmarks.
#
#   docker build -t zeyrek-zemberek benchmarks/zemberek
#   docker run --rm -v "$PWD/benchmarks/out:/work" zeyrek-zemberek SENTENCES OUTPUT
FROM maven:3.9-eclipse-temurin-17 AS build
WORKDIR /build
COPY pom.xml .
COPY src src
RUN mvn -q -B package

FROM eclipse-temurin:17-jre
COPY --from=build /build/target/zemberek-benchmark.jar /zemberek-benchmark.jar
WORKDIR /work
ENTRYPOINT ["java", "-Xmx2g", "-jar", "/zemberek-benchmark.jar"]
