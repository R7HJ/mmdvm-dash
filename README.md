## mmdvm-dash
Лёгкий дашборд (монитор) на python, для [обновлённого MMDVM-Host](https://github.com/g4klx), работающий через MQTT и не изнашивающий SD-карту в Raspberry Pi!

Сначала [прочитайте статью](https://r7hj.gitverse.site/n/mmdvm-host.html) о том как собрать из исходников DV точку доступа.

![Скриншот](mmdvm-dash.webp)

### Установка

```bash
sudo apt update
sudo apt install -y mosquitto jq
sudo apt install -y python3-fastapi python3-uvicorn python3-paho-mqtt
```
Теперь клонируем проект

```bash
cd /opt/
git clone https://github.com/R7HJ/mmdvm-dash.git
```

В конфигурационных файлах всех модулей, нужно внести изменения указанные ниже. Важно правильно задать  Name= так как дашборд будет их искать!

```bash
mcedit /opt/MMDVM-Host/MMDVM-Host.ini

[Log]
....
MQTTLevel=1

[MQTT]
....
Name=mmdvm
```

```bash
mcedit /opt/DMRGateway/DMRGateway.ini

[Log]
....
MQTTLevel=1

[MQTT]
....
Name=dmrgw
```

```bash
mcedit /opt/YSFClients/YSFGateway/YSFGateway.ini

[Log]
....
MQTTLevel=1

[MQTT]
....
Name=ysfgw
```

Cоздайте конфигурацию для mqtt.

```bash
sudo mcedit /etc/mosquitto/conf.d/mmdvm.conf

listener 1883 127.0.0.1
allow_anonymous true
persistence false
log_dest none
```

Для запуска используем строку ниже. Запуск происходит от имени текущего пользователя.

```bash
python3 /opt/mmdvm-dash/mmdvm_dash.py > /dev/null 2>&1 &
```

Отдельный HTTP сервер ставить нее нужно!
Перезапустим mqtt и зайдём браузером на http://ip-вашей-raspberry:8080 (*не https а именно http*). 

```bash
sudo systemctl restart mosquitto
sudo systemctl enable mosquitto
```

1. Чтобы видеть уровни сигналов из эфира - заполните файл /opt/MMDVM-Host/RSSI.dat
2. Чтобы вместо DMR ID видеть позывные - обновите файл /opt/MMDVM-Host/DMRIds.dat

R7HJ *(BM TG 250617)*
