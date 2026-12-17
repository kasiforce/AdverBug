# Extend the pinned benchmark image with its optional CPU training stack.
FROM adverbug-python-dowhy:loc100

RUN python -m pip install --no-cache-dir \
      --extra-index-url https://download.pytorch.org/whl/cpu \
      'torch==2.4.1+cpu' 'pytorch-lightning<2.0'
