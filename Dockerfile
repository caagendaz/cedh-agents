FROM maven:3.9.16-eclipse-temurin-21@sha256:99e61abcff91a9b1333463bd8451fb18495d6eba9250ac66a338b518f8278320
RUN apt-get update && apt-get install -y --no-install-recommends curl git openssl procps python3 util-linux && rm -rf /var/lib/apt/lists/*

# Forge at a pinned commit. The sed turns off launch4j, which packs a Windows .exe that nobody here needs and fails on ARM.
ARG FORGE_COMMIT=9a6467e9bc2bc3fc3924d0d9d2bef631f8d950a6
WORKDIR /repo/forge
RUN git init -q && git fetch -q --depth 1 https://github.com/Card-Forge/forge "$FORGE_COMMIT" && git checkout -q FETCH_HEAD \
 && sed -i 's#<headerType>gui</headerType>#<skip>true</skip>&#' forge-gui-desktop/pom.xml \
 && mvn -q -B -pl forge-gui-desktop -am package -DskipTests -Dcheckstyle.skip \
 && rm -rf ~/.m2

WORKDIR /repo
COPY table table
RUN mkdir -p build/classes && javac -nowarn -cp "$(ls forge/forge-gui-desktop/target/*-jar-with-dependencies.jar)" -d build/classes table/MtgTable.java
COPY scripts scripts
COPY tests tests
# Passed to Java by start.sh, so that the port published in compose.yaml reaches the table.
ENV JOPT=-Dbind=0.0.0.0
CMD ["sleep", "infinity"]
