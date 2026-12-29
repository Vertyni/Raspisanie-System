FROM python:3.13-slim

WORKDIR /app

COPY common/ .

RUN groupadd -g 1000 user && useradd -u 1000 -g user -s /bin/bash -m user

COPY telegram-bot/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY common/common-requirements.txt .
RUN pip install --no-cache-dir -r common-requirements.txt

COPY --chown=user:user telegram-bot/ .
COPY --chown=user:user photos/ ./photos/

USER user

CMD ["python", "bot.py"]