# Apache Jena Fuseki serving the ontology as a read-only SPARQL endpoint.
#
# The Jena project ships build tooling (jena-fuseki-docker), not an image, so the image is built here
# the way that tooling does it: the server jar comes from Maven Central and is checked against the
# SHA-1 published next to it. That check catches a damaged download; it is not a pinned digest.
FROM eclipse-temurin:21-jre

# Jena 6 needs Java 21 or later.
ARG JENA_VERSION=6.3.0
ARG MAVEN_REPO=https://repo1.maven.org/maven2
ARG JAR_URL=${MAVEN_REPO}/org/apache/jena/jena-fuseki-server/${JENA_VERSION}/jena-fuseki-server-${JENA_VERSION}.jar

WORKDIR /fuseki
ADD ${JAR_URL} fuseki-server.jar
ADD ${JAR_URL}.sha1 fuseki-server.jar.sha1
RUN echo "$(cut -d' ' -f1 fuseki-server.jar.sha1)  fuseki-server.jar" | sha1sum -c - \
    && chmod 0444 fuseki-server.jar
COPY config.ttl /fuseki/config.ttl

ENV JAVA_TOOL_OPTIONS="-Xmx512m"
USER 1000:1000
EXPOSE 3030

# FusekiMainCmd is the server without the admin area and the UI, and it keeps nothing on disk.
# (java -jar on this jar starts the UI server instead.)
ENTRYPOINT ["java", "-cp", "/fuseki/fuseki-server.jar", "org.apache.jena.fuseki.main.cmds.FusekiMainCmd"]
CMD ["--config=/fuseki/config.ttl"]
