FROM adverbug-graphhopper:lloc50
USER root
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/adver-venv && /opt/adver-venv/bin/pip install --no-cache-dir openai==2.54.0
ENV PATH="/opt/adver-venv/bin:${PATH}"
COPY review.json /graphhopper-review.json
COPY verify.py /verify-graphhopper.py
RUN python3 /verify-graphhopper.py
RUN mvn -B -ntp -DskipTests -Dmaven.javadoc.skip=true test-compile
