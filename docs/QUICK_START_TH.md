# ทดสอบ Backend หน่วยงานผ่าน SSH tunnel

ใช้ฐานเดิม `YOUR_DATABASE` และตาราง `d506svc_*` ไม่ต้องสร้างฐานใหม่
Backend มีฟอร์มยื่นคำขอ หน้าติดตาม และหน้าจัดการเจ้าหน้าที่พร้อมทดสอบ

## 1. ส่งโค้ดไปเซิร์ฟเวอร์

เปิด **PowerShell บน Windows** รันทีละบรรทัด:

```powershell
$D506Zip = Join-Path $env:USERPROFILE 'Downloads\D506_service_main.zip'
Invoke-WebRequest -Uri 'https://github.com/tockti2hospital-del/D506_service/archive/refs/heads/main.zip' -OutFile $D506Zip
scp $D506Zip appuser@YOUR_SSH_HOST:~/D506_service_main.zip
```

`scp` ถามรหัส **SSH** ให้กรอกใน terminal ตามปกติ
หากไม่มี scp ใช้ WinSCP ส่งไฟล์ ZIP ไปที่ home ของ appuser ได้

## 2. ติดตั้งใน PuTTY/SSH บน Linux หน่วยงาน

ล็อกอิน `appuser@YOUR_SSH_HOST` แล้วรัน:

```bash
python3 -m zipfile -e ~/D506_service_main.zip ~/d506-service-test
cd ~/d506-service-test/D506_service-main/backend
python3 install.py
```

ตัวติดตั้งใช้ Python 3.10 ขึ้นไป รวมถึง Python 3.14 ติดตั้งเฉพาะ `.venv` ของโปรเจกต์ ไม่ใช้ sudo
กรณี `ensurepip is not available` จะสร้าง venv แบบไม่มี pip แล้วใช้ `pip.pyz` จาก PyPA ไม่ต้องติดตั้งแพ็กเกจระบบ
ต้องดาวน์โหลด dependencies ผ่าน HTTPS ได้ หากเซิร์ฟเวอร์ออกอินเทอร์เน็ตไม่ได้ ดูส่วน offline ด้านล่าง

แทน YOUR_SSH_HOST, appuser, YOUR_DATABASE และ DB_USER ด้วยค่าจากผู้ดูแลก่อนใช้คำสั่ง ตัวอย่างนี้ไม่มีข้อมูลเซิร์ฟเวอร์ของหน่วยงาน

กรอกชื่อฐานและผู้ใช้เอง ส่วน host/port กด Enter ใช้ค่าบนเครื่องเดียวกันได้:

| ช่อง | ค่า |
|---|---|
| MySQL host | `127.0.0.1` |
| MySQL port | `3306` |
| ชื่อฐานข้อมูล | `YOUR_DATABASE` |
| ผู้ใช้ MySQL | `DB_USER` |
| รหัสผ่าน | รหัส **MySQL** เดิม ไม่ใช่ SSH |

ถ้ายังไม่มี Admin จะให้ตั้งชื่อ อีเมล และรหัสผ่านเจ้าหน้าที่อย่างน้อย 12 ตัวอักษร
บัญชีนี้ใช้ล็อกอินเว็บ แยกจากบัญชี MySQL/SSH ค่าเชื่อมต่อเก็บเฉพาะ `backend/instance/config.json` สิทธิ์ 0600 และถูกกันออกจาก Git

## 3. ตรวจ workflow และเริ่ม API

รันบนเซิร์ฟเวอร์ ในโฟลเดอร์ backend:

```bash
.venv/bin/python check_mysql.py
.venv/bin/python manage.py start
.venv/bin/python manage.py status
```

`check_mysql.py` ตรวจ 6 ตาราง InnoDB ความสัมพันธ์ และ workflow จังหวัด → IT → สำเร็จ โดยใช้ข้อมูลสมมติภายใน transaction แล้ว rollback ไม่เก็บผู้ใช้หรือคำขอทดสอบไว้ อาจเกิดช่องว่างของเลข auto-increment ตามปกติ ตรวจ metadata/trigger ได้เท่าที่บัญชีฐานมีสิทธิ์มองเห็น
ถ้าตรวจไม่ผ่าน ให้แก้ข้อผิดพลาดก่อนเริ่ม API ไม่ต้องรัน SQL สร้างฐานทับของเดิม

เมื่อสำเร็จ status ต้องแสดง `running: true` และ `database: connected`
พอร์ตเว็บคือ **8765** บน loopback แยกจาก API probe พอร์ต 18000 ที่เคยทดสอบ

## 4. เปิด SSH tunnel แล้วเปิดเว็บ

ทางเลือก A: **PowerShell บน Windows** เปิดอีกหน้าต่างแล้วรัน:

```powershell
ssh -N -T -L 127.0.0.1:18765:127.0.0.1:8765 -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 appuser@YOUR_SSH_HOST
```

กรอกรหัส SSH แล้วหน้าต่างจะค้างนิ่งตามปกติ ให้เปิดค้างไว้

ทางเลือก B: **PuTTY** ไปที่ Change Settings → Connection → SSH → Tunnels:

- Source port: `127.0.0.1:18765`
- Destination: `127.0.0.1:8765`
- เลือก Local และ Auto แล้วกด Add → Apply

เปิดเบราว์เซอร์บน Windows:

- เว็บเต็ม: **http://127.0.0.1:18765/**
- เจ้าหน้าที่: **http://127.0.0.1:18765/#staff**
- ตรวจฐานผ่าน API: **http://127.0.0.1:18765/api/health**

เส้นทางคือ Windows → SSH tunnel → Python API บนหน่วยงาน → MySQL ในเครื่องเดียวกัน
HTTP ช่วงทดลองอยู่บน loopback และส่งผ่าน SSH ที่เข้ารหัสแล้ว

## 5. ทดลองหนึ่งคำขอให้ครบ

1. ยื่นข้อมูลสมมติ เลือกอำเภอและหน่วยบริการ ตรวจรหัสที่เติมให้อัตโนมัติ
2. เลขบัตรต้องผ่าน checksum เช่นเลขทดสอบ `1234567890121` โทรศัพท์ทดสอบ `0800000000`
3. เก็บรหัสติดตามที่แสดงตอนยื่นสำเร็จ แล้วลองหน้าติดตาม
4. เข้าเจ้าหน้าที่ด้วย Admin ที่ตั้งตอนติดตั้ง
5. เปลี่ยน รอตรวจสอบ → จังหวัดดำเนินการ → รอ IT → IT ดำเนินการ → สำเร็จ
6. หน้าติดตามต้องแสดงสถานะล่าสุด และไม่เห็นบันทึกภายใน

คำขอที่ส่งผ่านฟอร์ม **บันทึกจริง** ต่างจากตัวตรวจแบบ rollback ให้ใช้ข้อมูลสมมติและลงหมายเหตุว่าเป็นการทดสอบ

## คำสั่งระหว่างทดสอบ

```bash
cd ~/d506-service-test/D506_service-main/backend
.venv/bin/python manage.py status
.venv/bin/python manage.py stop
.venv/bin/python manage.py start
.venv/bin/python configure.py --add-staff
```

ผู้ดูแลที่ลืมรหัสผ่านหน้าเว็บ รัน `.venv/bin/python configure.py --reset-password` แล้วเลือกบัญชีของตัวเองและพิมพ์รหัสใหม่ ส่วนเจ้าหน้าที่คนอื่นให้ผู้ดูแลตั้งรหัสใหม่ในหน้าเว็บ

เพิ่มเจ้าหน้าที่เลือก role `province`, `it` หรือ `admin`
`manage.py` เป็นกระบวนการทดลองแบบ background ยังไม่เริ่มอัตโนมัติหลัง reboot
ถ้าพอร์ต 8765 มีผู้ใช้อยู่ ให้เปลี่ยนด้วย `.venv/bin/python configure.py --port 18766` แล้วแก้ปลายทาง tunnel ให้ตรงกัน ไม่หยุดโปรเซสของงานอื่น

## ติดตั้ง offline

เตรียม `pip.pyz` จาก https://bootstrap.pypa.io/pip/pip.pyz และ `wheelhouse` ที่มี **pip กับ dependencies ครบ** จากเครื่องที่ออกอินเทอร์เน็ตได้ แล้วคัดลอกมาใน backend
wheel ที่มี native code ต้องตรงกับ Python 3.14/สถาปัตยกรรม/Linux ของเซิร์ฟเวอร์ ใช้ wheel สำหรับ Windows แทนไม่ได้

```bash
python3 install.py --pip-bootstrap ./pip.pyz --wheelhouse ./wheelhouse
```

## เมื่อผู้ดูแลพร้อม

GitHub Pages ยังเรียก loopback ของหน่วยงานผ่าน tunnel นี้ไม่ได้ ทดสอบเว็บ localhost ข้างต้นก่อน
เมื่อได้ URL HTTPS ให้ทำตาม [SERVER_ADMIN_TH.md](SERVER_ADMIN_TH.md)
อีเมล Push และสรุป LINE ยังไม่ได้เชื่อมบริการส่งจริงในรุ่นนี้
