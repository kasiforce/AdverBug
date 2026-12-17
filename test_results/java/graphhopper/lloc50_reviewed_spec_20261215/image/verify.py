import hashlib,json
from pathlib import Path
root=Path('/testbed')
review=json.loads(Path('/graphhopper-review.json').read_text())
for record in review['review']:
    source=root/record['src_file']
    if hashlib.sha256(source.read_bytes()).hexdigest()!=record['source_sha256']:
        raise RuntimeError('Source differs from reviewed specification: '+record['src_file'])
print('Verified all 30 GraphHopper source targets against reviewed repository files',flush=True)
