FROM python:3.12.14-slim
RUN apt-get update && apt-get install --no-install-recommends -y git \
    && rm -rf /var/lib/apt/lists/*
COPY runner.py test_contract.py candidate_worker.py /opt/verifier/
USER 65532:65532
WORKDIR /work
ENTRYPOINT ["python", "-I", "/opt/verifier/runner.py"]
