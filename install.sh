
#!/bin/bash

set -e

DIR="/opt/roy-panel"



echo "1/5 安装依赖 (python3, sysstat, stress-ng)..."

sudo apt-get update -qq

sudo apt-get install -y -qq python3 sysstat stress-ng >/dev/null

sudo sed -i 's/ENABLED="false"/ENABLED="true"/' /etc/default/sysstat 2>/dev/null || true

sudo systemctl enable --now sysstat >/dev/null 2>&1 || true



echo "2/5 初始化日志文件与保活脚本..."

sudo touch /var/log/keepalive-metrics.jsonl /var/log/keepalive-events.jsonl

sudo chmod 666 /var/log/keepalive-metrics.jsonl /var/log/keepalive-events.jsonl

sudo cp "$DIR/auto-keepalive.sh" /usr/local/bin/auto-keepalive.sh

sudo chmod +x /usr/local/bin/auto-keepalive.sh "$DIR/keepalive-panel.py"

(sudo crontab -l 2>/dev/null | grep -v 'auto-keepalive.sh'; echo "0 * * * * /usr/local/bin/auto-keepalive.sh") | sudo crontab -



echo "3/5 配置 systemd 后台服务..."

sudo tee /etc/systemd/system/keepalive-panel.service > /dev/null << 'SVC'

[Unit]

Description=Roy VPS Keepalive & Monitor Panel

After=network.target



[Service]

Type=simple

ExecStart=/usr/bin/python3 /opt/roy-panel/keepalive-panel.py

Restart=always

RestartSec=3



[Install]

WantedBy=multi-user.target

SVC

sudo systemctl daemon-reload

sudo systemctl enable --now keepalive-panel



echo "4/5 配置全局 up 更新命令..."

sudo tee /usr/local/bin/up > /dev/null << 'UP'

#!/bin/bash

cd /opt/roy-panel && git pull --ff-only && [ -f /opt/roy-panel/auto-keepalive.sh ] && sudo cp /opt/roy-panel/auto-keepalive.sh /usr/local/bin/auto-keepalive.sh && sudo chmod +x /usr/local/bin/auto-keepalive.sh; [ -f /opt/roy-panel/keepalive-check.sh ] && sudo cp /opt/roy-panel/keepalive-check.sh /usr/local/bin/keepalive-check.sh && sudo chmod +x /usr/local/bin/keepalive-check.sh; sudo systemctl restart keepalive-panel && echo "✅ 面板与脚本已更新并重启"

UP

sudo chmod +x /usr/local/bin/up




echo "4.5/5 安装保活自检脚本与每小时自动巡检..."
if [ -f /opt/roy-panel/keepalive-check.sh ]; then
  sudo cp /opt/roy-panel/keepalive-check.sh /usr/local/bin/keepalive-check.sh
  sudo chmod +x /usr/local/bin/keepalive-check.sh
  (sudo crontab -l 2>/dev/null | grep -v "keepalive-check.sh"; echo "15 * * * * /usr/local/bin/keepalive-check.sh --cron") | sudo crontab -
  sudo /usr/local/bin/keepalive-check.sh --cron || true
fi

echo "5/5 放行 11100 端口..."

sudo ufw allow 11100/tcp 2>/dev/null || true

sudo iptables -C INPUT -p tcp --dport 11100 -j ACCEPT 2>/dev/null || sudo iptables -I INPUT -p tcp --dport 11100 -j ACCEPT 2>/dev/null || true



echo "🎉 部署完成！访问 http://$(curl -s ifconfig.me):11100"

