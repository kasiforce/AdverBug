# Keep the pinned checkout and plotly support from the evaluation base image.
FROM adverbug-python-darts:loc100-eval-deps

RUN python -m pip install --no-cache-dir \
      --extra-index-url https://download.pytorch.org/whl/cpu \
      'torch==2.6.0+cpu' 'pytorch-lightning==2.6.6'
