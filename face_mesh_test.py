import os
import cv2
import mediapipe as mp
import time

print("mediapipe 版本：", mp.__version__)

# 当前脚本所在文件夹
script_path = os.path.abspath(__file__)
script_dir = os.path.dirname(script_path)
# 模型就在这个文件夹！
model_path = os.path.join(script_dir, "face_landmarker.task")

print(f"脚本：{script_path}")
print(f"脚本目录：{script_dir}")
print(f"模型路径：{model_path}")

if os.path.exists(model_path):
    print("✅ 找到模型！")
else:
    print("❌ 找不到！")
    exit()

from mediapipe.tasks import python
from mediapipe.tasks.python import vision

BaseOptions = python.BaseOptions
FaceLandmarker = vision.FaceLandmarker
FaceLandmarkerOptions = vision.FaceLandmarkerOptions
VisionRunningMode = vision.RunningMode

options = FaceLandmarkerOptions(
    base_options=BaseOptions(model_asset_path=model_path),
    running_mode=VisionRunningMode.VIDEO,
    num_faces=1,
    min_face_detection_confidence=0.3,
    min_face_presence_confidence=0.3,
    min_tracking_confidence=0.3
)

detector = FaceLandmarker.create_from_options(options)

cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
if not cap.isOpened():
    print("❌ 摄像头打不开")
    exit()
print("✅ 摄像头启动成功")

while cap.isOpened():
    ret, frame = cap.read()
    if not ret:
        print("❌ 读不到画面")
        break

    ts = int(time.time() * 1000)
    rgb_img = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_img)
    res = detector.detect_for_video(mp_img, ts)

    if res.face_landmarks:
        print("✅ 抓到人脸！")
        for face in res.face_landmarks:
            for p in face:
                x = int(p.x * frame.shape[1])
                y = int(p.y * frame.shape[0])
                cv2.circle(frame, (x, y), 2, (0, 255, 0), -1)
    else:
        print("❌ 没找到人脸")

    frame = cv2.flip(frame, 1)
    cv2.imshow("Face Mesh | Press q", frame)

    if cv2.waitKey(1) & 0xFF == ord("q"):
        print("👉 用户按 q，退出")
        break

cap.release()
cv2.destroyAllWindows()
print("程序结束")
