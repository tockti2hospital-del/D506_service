# D506 API

JSON UTF-8 เวลาในฐาน/API เป็น UTC หน้าเว็บแสดง Asia/Bangkok
ใช้ 6 ตารางเดิม d506svc_districts/facilities/staff/requests/request_history/settings โค้ดไม่สร้าง/ลบตาราง แต่ลบแถวข้อมูลได้ บัญชี MySQL จึงต้องมีสิทธิ์ SELECT/INSERT/UPDATE/DELETE ไม่ใช้สิทธิ์ REFERENCES

## ผู้ยื่นจาก GitHub Pages

| Method | Path | ผลลัพธ์ |
|---|---|---|
| GET | `/api/public/bootstrap` | districts, facility_count, public_token/TTL, staff_url |
| GET | `/api/facilities?district_id=...` | code/name/facility_type เฉพาะหน่วย active ในอำเภอ |
| POST | `/api/requests` | สร้างคำขอและประวัติใน transaction เดียว คืน request_no/tracking_token |
| POST | `/api/track` | รับ tracking_token คืนสถานะและประวัติ applicant ไม่คืนข้อมูลบุคคล |

ใช้ exact Origin ที่ตั้งไว้ `credentials: omit` และ public POST ต้องมี Content-Type: application/json กับ X-D506-Public-Token จาก bootstrap token ผูก origin อายุ 1 ชั่วโมง ไม่ให้สิทธิ์ staff
tracking_token แสดงตอนยื่นสำเร็จ เก็บในฐานเป็น SHA-256

ข้อมูลยื่นประกอบด้วย district_id (integer), facility_code (string), request_type, first_name, last_name, citizen_id, position, phone, email, change_details
request_type: new_account/change_name/change_phone/change_email การแก้ไขต้องมี change_details
API ตรวจหน่วยตรงอำเภอ/active, เลขบัตร 13 หลัก+checksum, โทรศัพท์ 9–10 หลัก, email และความยาวข้อมูล
รหัสเก็บเป็น string รักษาศูนย์นำหน้าและ GA0000022

## เจ้าหน้าที่/เว็บ origin เดียวกัน

หน้า `/` มีทั้งฟอร์มและ staff; GitHub เปิดหน้าเจ้าหน้าที่ที่ API origin /#staff ใช้ first-party cookie + X-CSRF-Token

| Method | Path | การทำงาน |
|---|---|---|
| GET | `/api/health` | SELECT 1, status/database |
| GET | `/api/bootstrap` | CSRF/staff/master สำหรับ origin เดียว |
| POST | `/api/staff/login` | email/password หมุน session/CSRF |
| POST | `/api/staff/logout` | ล้าง session |
| GET | `/api/staff/requests?page=1&status=new` | รายการตามสิทธิ์ หน้าละ 50 และ counts |
| GET | `/api/staff/requests/{id}` | รายละเอียด เลขบัตรปิดบางส่วน ประวัติ และ actions |
| POST | `/api/staff/requests/{id}/identity` | เปิดเลขบัตรเต็ม พร้อมบันทึก internal audit |
| POST | `/api/staff/requests/{id}/status` | เปลี่ยนสถานะและเขียนประวัติใน transaction เดียว |
| PUT | `/api/staff/requests/{id}` | แก้ข้อมูลคำขอ (จังหวัดเฉพาะที่ยังไม่ปิด, admin ทุกคำขอ) ส่ง expected_updated_at และเว้น citizen_id ว่างได้ถ้าไม่เปลี่ยน |
| DELETE | `/api/staff/requests/{id}` | ลบคำขอพร้อมประวัติถาวร (admin) |
| GET, POST | `/api/staff/facilities` | ค้นหาด้วย q/district_id/page และเพิ่มหน่วยบริการ (admin) |
| PUT, DELETE | `/api/staff/facilities/{code}` | แก้ไข/ลบ รหัสเปลี่ยนไม่ได้ หน่วยที่มีคำขอลบไม่ได้ (admin) |
| GET, POST | `/api/staff/accounts` | รายการและเพิ่มบัญชีเจ้าหน้าที่ (admin) |
| PUT, DELETE | `/api/staff/accounts/{id}` | แก้ไข/ตั้งรหัสใหม่/ลบ บัญชีที่มีประวัติลบไม่ได้ (admin) |

การแก้คำขอบันทึกชื่อช่องที่แก้ในประวัติภายใน ส่วนการลบคำขอและการจัดการหน่วยบริการ/บัญชีบันทึกเป็นบรรทัด `audit` ใน service log พร้อมรหัสเจ้าหน้าที่
การตั้งรหัสผ่านใหม่ทำให้ session เดิมของบัญชีนั้นหมดอายุ

status body: `{"expected_status":"new","status":"prov","note":"เริ่มตรวจสอบ","visibility":"applicant"}`
visibility เป็น applicant/internal ถ้า expected_status ไม่ตรงฐานตอบ 409 ให้โหลดรายการใหม่

| เดิม | เปลี่ยนเป็น | บทบาท |
|---|---|---|
| new | prov / more / cancel | province |
| prov | waitit / more / done / cancel | province |
| waitit | it / more | it |
| waitit | cancel | province |
| it | done / more / cancel | it |
| more | prov / cancel | province |
| more | it | it |
| done/cancel | ไม่มี | ปิดคำขอ |

admin ใช้ transitions ทั้งหมด แต่ข้ามลำดับที่ไม่มีไม่ได้ IT เห็นเฉพาะ waitit/it หรือ assigned ให้ตน ส่วน province/admin เห็นทุกรายการ
SLA จังหวัด 2 วันทำการ/IT 2 วันทำการ ข้ามเสาร์อาทิตย์และ holidays ที่กำหนด ต้องเติมวันหยุดราชการตามปีจริง
error เป็น JSON: 400 ข้อมูล, 401 ยังไม่ล็อกอิน, 403 origin/CSRF/สิทธิ์, 404 ไม่พบ/ไม่มีสิทธิ์, 409 สถานะเปลี่ยน, 413 body ใหญ่, 429 เรียกถี่, 503 ฐานขัดข้อง
staff routes ไม่มี CORS และไม่ส่ง SQL/error ที่มีข้อมูลบุคคลกลับผู้ใช้
