FROM python:3.14.11-alpine@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193
RUN adduser -D -u 10001 app && mkdir /data && chown app /data
WORKDIR /app
COPY db.py api.py seed.json ./
USER app
ENV DB_PATH=/data/stock.db PORT=8080
EXPOSE 8080
CMD ["python", "api.py"]
