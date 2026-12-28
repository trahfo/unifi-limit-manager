FROM python:3.12-alpine

WORKDIR /app

COPY backend /app/backend
COPY frontend/dist /app/frontend/dist
COPY run.sh /run.sh
RUN chmod +x /run.sh

CMD ["/run.sh"]
