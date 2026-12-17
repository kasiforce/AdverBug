# Extend the pinned benchmark image without changing its repository checkout.
FROM adverbug-python-darts:loc100

RUN python -m pip install --no-cache-dir 'plotly==6.5.2'
