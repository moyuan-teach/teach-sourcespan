FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN mkdir /data && chown 10001:10001 /data && chmod 700 /data
COPY evidence_rag/ /app/evidence_rag/
COPY sourcespan/ /app/sourcespan/
USER 10001:10001
EXPOSE 8766
HEALTHCHECK --interval=20s --timeout=5s --retries=3 CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8766/api/health',timeout=3).close()"]
ENTRYPOINT ["python", "-m", "sourcespan", "--db", "/data/library.sqlite3"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8766"]
