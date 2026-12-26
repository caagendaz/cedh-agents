FROM maven:3.9.16-eclipse-temurin-21@sha256:99e61abcff91a9b1333463bd8451fb18495d6eba9250ac66a338b518f8278320 AS table
RUN apt-get update && apt-get install -y --no-install-recommends curl git openssl procps python3 util-linux && rm -rf /var/lib/apt/lists/*

# Forge at a pinned commit. The sed turns off launch4j, which packs a Windows .exe that nobody here needs and fails on ARM.
ARG FORGE_COMMIT=9a6467e9bc2bc3fc3924d0d9d2bef631f8d950a6
WORKDIR /repo/forge
RUN git init -q && git fetch -q --depth 1 https://github.com/Card-Forge/forge "$FORGE_COMMIT" && git checkout -q FETCH_HEAD \
 && sed -i 's#<headerType>gui</headerType>#<skip>true</skip>&#' forge-gui-desktop/pom.xml \
 && mvn -q -B -pl forge-gui-desktop -am package -DskipTests -Dcheckstyle.skip \
 && rm -rf ~/.m2

# For the pilots' tools, table/mcp_server.py.
RUN apt-get update && apt-get install -y --no-install-recommends python3-pip && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir --break-system-packages mcp==2.4.1

WORKDIR /repo
# Our changes to Forge. Only the files they touch are compiled again, into build/classes, which every table has before Forge's jar on its class path.
COPY forge-patches forge-patches
RUN git -C forge apply /repo/forge-patches/*.patch && mkdir -p build/classes \
 && (cd forge && git diff --name-only -- '*.java' | xargs javac -nowarn -proc:none -cp "$(ls forge-gui-desktop/target/*-jar-with-dependencies.jar)" -d ../build/classes)
COPY table table
RUN javac -nowarn -cp "$(ls forge/forge-gui-desktop/target/*-jar-with-dependencies.jar)" -d build/classes table/*.java
COPY scripts scripts
# Passed to Java by start.sh, so that the port published in compose.yaml reaches the table.
ENV JOPT=-Dbind=0.0.0.0
CMD ["sleep", "infinity"]

# The scripted checks, with the decks they play and the pilots' prompt. Last, so that a plain `docker build .` makes an image that can run them.
FROM table AS test
# Each check starts Forge anew and runs for seconds, too short for Java's slower, stronger compiler to pay off. Games keep it.
ENV JAVA_TOOL_OPTIONS=-XX:TieredStopAtLevel=1
COPY league/decks league/decks
COPY league/notebooks/_template.md league/notebooks/
COPY league/PILOT-PROMPT.txt league/
COPY league/setups/example.toml league/setups/
COPY tests tests
CMD ["tests/all.sh"]
