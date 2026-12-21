## mmdvm-dash
Лёгкий дашборд (монитор) на python, для [обновлённого MMDVM-Host](https://github.com/g4klx), работающий через MQTT и не изнашивающий SD-карту в Raspberry Pi.

Сначала [прочитайте статью](https://r7hj.gitverse.site/n/mmdvm-host.html) о том как собрать hotspot из новых исходников g4klx.

![Скриншот](mmdvm-dash.png)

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

В конфигурационных файлах всех модулей, нужно активировать MQTTLevel.

```bash
mcedit /opt/MMDVM-Host/MMDVM-Host.ini

[Log]
....
MQTTLevel=1
```

```bash
mcedit /opt/DMRGateway/DMRGateway.ini

[Log]
....
MQTTLevel=1
```

```bash
mcedit /opt/YSFClients/YSFGateway/YSFGateway.ini

[Log]
....
MQTTLevel=1
```

Cоздайте конфигурацию для mqtt-брокера.

```bash
sudo mcedit /etc/mosquitto/conf.d/mmdvm.conf

listener 1883 127.0.0.1
allow_anonymous true
persistence false
log_dest none
```

Для запуска (от имени текущего пользователя) используем строку ниже.

```bash
python3 /opt/mmdvm-dash/mmdvm_dash.py > /dev/null 2>&1 &
```

Перезапустите mqtt-брокер и включите автозапуск. 

```bash
sudo systemctl restart mosquitto
sudo systemctl enable mosquitto
```

Отдельный HTTP сервер не нужен! 
Зайдите браузером на `http://ip-вашей-raspberry:8080` (*не https а именно http*). 

R7HJ *(BM TG 250617)*
