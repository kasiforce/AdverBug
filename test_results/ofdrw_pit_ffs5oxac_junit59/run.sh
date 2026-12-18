#!/usr/bin/env bash
set -e
cd /data/home/cjy/Adver_bug
out=$(mktemp -d "$PWD/test_results/ofdrw_pit_run_XXXXXXXX")
python - "$out" <<'PY'
import json,sys
from pathlib import Path
item = json.loads(Path('results/lloc50_cross_language/deepseek_flash_src/java/ofdrw.json').read_text())[3]
Path(sys.argv[1], 'input.json').write_text(json.dumps([item]))
PY
docker run --rm -v "$out":/results -v "$out"/input.json:/testbed/input.json:ro -v /data/home/cjy/Adver_bug/eval/eval_java_mut.py:/tmp/pit_worker.py:ro java-repo-ofdrw bash -ec 'sed -i "0,/<plugins>/s|<plugins>|<plugins><plugin><groupId>org.pitest</groupId><artifactId>pitest-maven</artifactId><version>1.15.3</version><dependencies><dependency><groupId>org.pitest</groupId><artifactId>pitest-junit5-plugin</artifactId><version>1.2.1</version></dependency></dependencies></plugin>|" ofdrw-layout/pom.xml
if ! grep -q pitest-junit5 ofdrw-layout/pom.xml; then sed -i "s|</project>|<build><plugins><plugin><groupId>org.pitest</groupId><artifactId>pitest-maven</artifactId><version>1.15.3</version><dependencies><dependency><groupId>org.pitest</groupId><artifactId>pitest-junit5-plugin</artifactId><version>1.2.1</version></dependency></dependencies></plugin></plugins></build></project>|" ofdrw-layout/pom.xml; fi
sed -i "0,/<dependencies>/s|<dependencies>|<dependencies><dependency><groupId>org.junit.jupiter</groupId><artifactId>junit-jupiter-engine</artifactId><version>5.9.2</version><scope>test</scope></dependency>|" ofdrw-layout/pom.xml
sed -i "s|<artifactId>junit-jupiter-api</artifactId>|<artifactId>junit-jupiter-api</artifactId><version>5.9.2</version>|" ofdrw-layout/pom.xml
export MAVEN_OPTS="-Dverbose=true"
exec python3 /tmp/pit_worker.py --worker'
python - "$out" <<'PY'
from eval.eval_java_mut import collect
from pathlib import Path
import json,sys
p = Path(sys.argv[1])
print(p, collect(p,json.loads((p/'input.json').read_text())[0],0))
PY
