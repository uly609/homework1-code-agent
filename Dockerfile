FROM python:3.12-slim

WORKDIR /app
COPY homework1/requirements.txt ./homework1/requirements.txt
RUN pip install --no-cache-dir -r homework1/requirements.txt

COPY backend ./backend
COPY scripts ./scripts
COPY examples ./examples
COPY benchmarks ./benchmarks

ENV PYTHONPATH=backend
ENV CODE_AGENT_PROVIDER=offline

EXPOSE 8765
CMD ["python", "scripts/review_web.py", "--host", "0.0.0.0", "--port", "8765"]
