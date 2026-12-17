FROM adverbug-sqlglot-check:latest
USER root
RUN python -c 'import subprocess,sys; sdk="2.48.0" if sys.version_info < (3,10) else "2.54.0"; subprocess.check_call([sys.executable,"-m","pip","install","--no-cache-dir","openai=="+sdk,"pytest-json-report","pytest-timeout","pytest-asyncio","pytest-mock"])'
COPY source/ /testbed/
COPY input.json /adver-input.json
COPY prepare.py /prepare-adver-project.py
RUN python /prepare-adver-project.py
