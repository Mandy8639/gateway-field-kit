# Deployment check image for the Gateway Field Kit.
# The kit is a library plus a frozen eval, not a server, so the image
# proves the deployment the way the runbook prescribes: install, run
# the test suite, run the frozen eval, rebuild the demo snapshot.
# Building this image was NOT VERIFIED in the environment where the
# kit was authored (no Docker daemon there); the same commands are
# what CI runs and what was verified locally with plain Python.
FROM python:3.12-slim
WORKDIR /kit
COPY . /kit
RUN pip install --no-cache-dir pytest
RUN python -m pytest tests/ -q
RUN python eval/run_eval.py
RUN python scripts/make_snapshot.py
CMD ["python", "eval/run_eval.py"]
