import os
import cv2
import mediapipe as mp
import time
import math
import numpy as np

print("mediapipe 版本：", mp.__version__)

script_path = os.path.abspath(__file__)
script_dir = os.path.dirname(script_path)
model_path = os.path.join(script_dir, "face_landmarker.task")

print(f"脚本：{script_path}")
print(f"模型路径：{model_path}")

if not os.path.exists(model_path):
    print("❌ 找不到模型！")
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

# 眼睛关键点
LEFT_EYE_IDX  = [33, 160, 158, 133, 153, 144]
RIGHT_EYE_IDX = [362, 385, 387, 263, 373, 380]

# 头部姿态基准点：鼻尖 / 下巴 / 左外眼角 / 右外眼角 / 左嘴角 / 右嘴角
HEAD_IDX = {
    "nose": 1,
    "chin": 152,
    "left_eye": 33,
    "right_eye": 263,
    "left_mouth": 61,
    "right_mouth": 291,
}

# 标准 3D 面部模型点（相对位置即可，单位任意）
MODEL_3D = np.array([
    (0.0,    0.0,    0.0),     # 鼻尖
    (0.0,  -63.6,  -12.5),     # 下巴
    (-43.3, 32.7,  -26.0),     # 左外眼角
    (43.3,  32.7,  -26.0),     # 右外眼角
    (-28.9,-28.9,  -24.1),     # 左嘴角
    (28.9, -28.9,  -24.1),     # 右嘴角
], dtype=np.float64)


def calc_ear(landmarks, indices, w, h):
    p = []
    for i in indices:
        x = int(landmarks[i].x * w)
        y = int(landmarks[i].y * h)
        p.append((x, y))
    v1 = math.hypot(p[1][0]-p[5][0], p[1][1]-p[5][1])
    v2 = math.hypot(p[2][0]-p[4][0], p[2][1]-p[4][1])
    hz = math.hypot(p[0][0]-p[3][0], p[0][1]-p[3][1])
    ear = (v1 + v2) / (2.0 * hz)
    return ear, p


def estimate_head_pose(landmarks, w, h):
    """返回 pitch(俯仰)、yaw(偏航)、roll(翻滚)，单位度"""
    idx_list = [HEAD_IDX["nose"], HEAD_IDX["chin"],
                HEAD_IDX["left_eye"], HEAD_IDX["right_eye"],
                HEAD_IDX["left_mouth"], HEAD_IDX["right_mouth"]]
    image_pts = np.array(
        [[landmarks[i].x * w, landmarks[i].y * h] for i in idx_list],
        dtype=np.float64
    )

    # 简易相机内参
    focal = w
    cam_mat = np.array([[focal, 0, w / 2],
                        [0, focal, h / 2],
                        [0, 0, 1]], dtype=np.float64)
    dist = np.zeros((4, 1))

    ok, rvec, _ = cv2.solvePnP(MODEL_3D, image_pts, cam_mat, dist)
    if not ok:
        return 0.0, 0.0, 0.0

    rmat, _ = cv2.Rodrigues(rvec)
    # 分解欧拉角
    yaw = math.degrees(math.atan2(rmat[0, 2], rmat[2, 2]))
    pitch = math.degrees(math.atan2(-rmat[1, 2],
                        math.sqrt(rmat[0, 2] ** 2 + rmat[2, 2] ** 2)))
    roll = math.degrees(math.atan2(rmat[1, 0], rmat[1, 1]))
    return pitch, yaw, roll


cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
if not cap.isOpened():
    print("❌ 摄像头打不开")
    exit()
print("✅ 摄像头启动成功！")
print("👉 操作提示：鼠标点视频窗口，按 q 或 ESC 退出！")

win_name = "Eye Blink | q / ESC exit"
cv2.namedWindow(win_name, cv2.WINDOW_NORMAL)
cv2.resizeWindow(win_name, 800, 600)

# 参数
EAR_THRESH_BASE = 0.217     # 正面时的基础阈值
ANGLE_PENALTY = 0.003       # 每偏 1 度，阈值下压多少
THRESH_FLOOR = 0.15         # 阈值下限，防止压没
CONFIRM_FRAMES = 3.8          # 连续多少帧低于阈值才算一次闭眼

blink_count = 0
closed_streak = 0           # 当前连续闭眼帧
already_counted = False      # 本次闭眼是否已计数

try:
    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break

        frame = cv2.flip(frame, 1)
        h, w = frame.shape[:2]

        ts = int(time.time() * 1000)
        rgb_img = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_img)
        res = detector.detect_for_video(mp_img, ts)

        if res.face_landmarks:
            for face in res.face_landmarks:
                lm = face

                ear_l, pts_l = calc_ear(lm, LEFT_EYE_IDX, w, h)
                ear_r, pts_r = calc_ear(lm, RIGHT_EYE_IDX, w, h)
                ear_avg = (ear_l + ear_r) / 2

                # 头部姿态
                pitch, yaw, roll = estimate_head_pose(lm, w, h)
                angle_bias = abs(pitch) + abs(yaw)

                # 动态阈值：头越歪，阈值越低（越难判定闭眼）
                dyn_thresh = EAR_THRESH_BASE - ANGLE_PENALTY * angle_bias
                dyn_thresh = max(dyn_thresh, THRESH_FLOOR)

                # 画眼睛绿点
                for x, y in pts_l + pts_r:
                    cv2.circle(frame, (x, y), 3, (0, 255, 0), -1)

                # 连续帧判定
                if ear_avg < dyn_thresh:
                    closed_streak += 1
                    if closed_streak >= CONFIRM_FRAMES and not already_counted:
                        blink_count += 1
                        already_counted = True
                else:
                    closed_streak = 0
                    already_counted = False

                # 显示信息
                cv2.putText(frame, f"EAR: {ear_avg:.3f}  Th: {dyn_thresh:.3f}",
                            (20, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 0, 0), 2)
                cv2.putText(frame, f"Blinks: {blink_count}",
                            (20, 65), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 255), 2)
                cv2.putText(frame, f"Pitch: {pitch:+.1f}  Yaw: {yaw:+.1f}",
                            (20, 100), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 200, 200), 2)

        cv2.imshow(win_name, frame)

        key = cv2.waitKey(1) & 0xFF
        if key == ord('q') or key == 27:
            print("\n👉 收到退出指令！")
            break
        if cv2.getWindowProperty(win_name, cv2.WND_PROP_VISIBLE) < 1:
            print("\n👉 你手动关闭了窗口！")
            break

finally:
    cap.release()
    cv2.destroyAllWindows()
    print(f"\n✅ 程序结束，总眨眼次数：{blink_count}")

