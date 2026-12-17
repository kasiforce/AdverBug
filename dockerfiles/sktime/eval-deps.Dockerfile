# Add optional CPU model and Dask dependencies to the pinned benchmark image.
FROM adverbug-sktime-check:latest

RUN python -m pip install --no-cache-dir \
      --extra-index-url https://download.pytorch.org/whl/cpu \
      'torch==2.6.0+cpu' 'transformers==4.40.2' 'dask[dataframe]'
