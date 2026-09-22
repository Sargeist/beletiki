FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MPLBACKEND=Agg \
    MPLCONFIGDIR=/opt/mplcache \
    DATA_DIR=/data \
    TZ=Europe/Bratislava

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Кэш шрифтов matplotlib строится при первой отрисовке и занимает секунды.
# Запекаем его в образ, чтобы первый график после рестарта не тормозил.
RUN mkdir -p /opt/mplcache && \
    python -c "import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt; f=plt.figure(); f.text(0.5,0.5,'Привет'); f.savefig('/tmp/warm.png'); print('кэш шрифтов готов')" && \
    rm -f /tmp/warm.png

COPY *.py ./

RUN mkdir -p /data

CMD ["python", "bot.py"]
