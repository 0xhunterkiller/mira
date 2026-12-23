FROM python:3.14.11-alpine@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193
RUN adduser -D -u 10001 app && mkdir /data && chown app /data
WORKDIR /app
COPY agent.py system_prompt.txt ./
USER app
ENV PORT=8700 STOCK_URL=http://stock:8080 MEMORY_PATH=/data/memory.json
EXPOSE 8700
CMD ["python", "agent.py"]
