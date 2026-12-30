ARG BUILD_FROM
FROM ${BUILD_FROM}

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip3 install --no-cache-dir -r /app/requirements.txt
COPY app/ /app/
# The version is read from here if the build does not pass BUILD_VERSION.
COPY config.yaml /app/addon_config.yaml

ARG BUILD_VERSION=dev
ENV GENERATOR_VERSION=${BUILD_VERSION}
CMD ["python3", "-u", "/app/main.py"]
