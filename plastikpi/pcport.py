import socket
import os
import sys
from datetime import datetime

if not hasattr(os, 'uname'):
    os.uname = lambda: ["Windows"]

try:
    import BlynkLib
except ImportError:
    print("HATA: Blynk kütüphanesi eksik.")
    sys.exit(1)

BLYNK_TEMPLATE_ID = "TMPL62cHumsvE"
BLYNK_TEMPLATE_NAME = "Microplastics Monitor"
BLYNK_AUTH = "84hfialfjJxbX_Lw5NKqBbt8k6sxySbV"

blynk = None
try:
    blynk = BlynkLib.Blynk(BLYNK_AUTH, server='blynk.cloud', port=80, heartbeat=30)
except Exception as e:
    print(f"[!] Blynk baglanti uyarisi: {e}")

TCP_IP = '0.0.0.0'
TCP_PORT = 12345
LOG_FOLDER = 'received_reports'
os.makedirs(LOG_FOLDER, exist_ok=True)

def run_server():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((TCP_IP, TCP_PORT))
    s.listen(5)
    s.settimeout(0.5)

    print(f"[*] Server Aktif ({TCP_IP}:{TCP_PORT})...")

    while True:
        if blynk is not None:
            try:
                blynk.run()
            except Exception:
                pass

        try:
            conn, addr = s.accept()
            with conn:
                chunks = []
                while True:
                    part = conn.recv(4096)
                    if not part:
                        break
                    chunks.append(part)
                data = b"".join(chunks).decode('utf-8', errors='replace')

                if data:
                    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                    file_path = os.path.join(LOG_FOLDER, f"report_{timestamp}.txt")
                    with open(file_path, 'w', encoding='utf-8') as f:
                        f.write(data)

                    print(f"\n[{addr[0]}] Rapor alindi:\n" + data)
                    print("-" * 30)

                    if blynk is not None:
                        try:
                            blynk.virtual_write(2, data + "\n" + "=" * 20 + "\n")
                        except Exception:
                            pass
        except socket.timeout:
            continue
        except Exception as e:
            print(f"[!] Soket hatasi: {e}")

if __name__ == "__main__":
    run_server()
