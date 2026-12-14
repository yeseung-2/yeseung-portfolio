# Small image that only runs the Bolt check. Build context: deploy/railway.
FROM python:3.12-slim
RUN pip install --no-cache-dir neo4j==6.4.1
COPY check_neo4j.py /
CMD ["python", "/check_neo4j.py"]
