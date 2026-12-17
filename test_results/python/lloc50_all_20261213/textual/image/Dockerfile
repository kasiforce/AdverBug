FROM adverbug-textual-check:latest
USER root
RUN python -m pip install --no-cache-dir openai==2.54.0 pytest-json-report pytest-timeout pytest-asyncio pytest-mock
COPY input.json /adver-input.json
COPY prepare.py /prepare-adver-project.py
RUN python /prepare-adver-project.py
