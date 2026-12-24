ARG BUILD_FROM
FROM ${BUILD_FROM}

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip3 install --no-cache-dir -r /app/requirements.txt
COPY app/ /app/

ARG BUILD_VERSION=dev
ENV HEATING_VERSION=${BUILD_VERSION}
CMD ["python3", "-u", "/app/main.py"]
