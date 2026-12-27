import subprocess, sys
from pptx import Presentation
from pptx.util import Emu

PPT = r"C:\Users\34123\Desktop\校园图书借阅管理系统_答辩_详细版.pptx"

# 1) 完整文字
r = subprocess.run([sys.executable, "-m", "markitdown", PPT], capture_output=True)
text = r.stdout.decode("utf-8", errors="replace")
print("=== D 部分文字（30-41页）===")
flag = False
for line in text.splitlines():
    if line.startswith("<!-- Slide number:"):
        n = int(line.split()[3])
        flag = 29 <= n <= 41
        if flag:
            print("\n" + line.strip())
        continue
    if flag and line.strip():
        print(line.strip())

# 2) 越界 / 溢出 / "答辩"字样
print("\n\n=== 检查 ===")
prs = Presentation(PPT)
FP = r"C:\Windows\Fonts\msyh.ttc"
from PIL import ImageFont
def font(pt): return ImageFont.truetype(FP, max(9,int(pt*0.9)))
def inch(v): return Emu(v).inches

issues = []
for idx in range(30, 42):
    s = prs.slides[idx-1]
    for sh in s.shapes:
        l,t,w,h = inch(sh.left),inch(sh.top),inch(sh.width),inch(sh.height)
        if l < -0.02 or t < -0.02 or l+w > 13.35 or t+h > 7.52:
            issues.append(f"s{idx} 越界 L{l:.2f} T{t:.2f} W{w:.2f} H{h:.2f}")
        if sh.has_text_frame and sh.text_frame.text.strip():
            for p in sh.text_frame.paragraphs:
                sz=14
                for run in p.runs:
                    if run.font.size: sz=run.font.size.pt; break
                txt="".join(run.text for run in p.runs)
                if not txt: continue
                f=font(sz); cur=""; lines=1
                for ch in txt:
                    if f.getlength(cur+ch) <= w*100-8: cur+=ch
                    else: lines+=1; cur=ch
                need=lines*sz*1.25/72
                if need > h+0.25:
                    issues.append(f"s{idx} 溢出? need{need:.2f}>box{h:.2f} :: {txt[:35]}")
print("越界/溢出:", "ALL OK" if not issues else " | ".join(issues))
print("答辩字样(全PPT):", [l.strip() for l in text.splitlines() if "答辩" in l])
print("总页数:", len(prs.slides._sldIdLst))
