"""Generates the mybuddy architecture diagrams (SVG and PNG) with the official AWS Architecture Icons
(icon package 07/2026, copied into ./icons). The layout uses fixed coordinates for a clean left-to-right flow.

    (cd docs/architecture && python3 architecture.py)

Requires `rsvg-convert` (librsvg) for the PNG export. Writes:
  mybuddy-architecture.svg / .png  (runtime view)
  mybuddy-deployment.svg / .png    (CDK deployment view)
"""

from __future__ import annotations

import base64
import shutil
import subprocess
from html import escape
from pathlib import Path

HERE = Path(__file__).parent
ICONS = HERE / "icons"

INK = "#232F3E"
MUTED = "#545B64"
FONT = "Helvetica, Arial, sans-serif"
FLOW = "#7B42BC"   # web & identity
AUDIO = "#01A88D"  # real-time audio
SIGV4 = "#ED7100"  # service-to-service, IAM-signed
OPS = "#8C9AA8"    # operations / deployment


def _icon_uri(name: str) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode((ICONS / name).read_bytes()).decode()


class Canvas:
    def __init__(self, w: int, h: int) -> None:
        self.w, self.h, self.parts = w, h, []
        self.defs = [
            f'<marker id="arrow-{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>'
            for k, c in {"flow": FLOW, "audio": AUDIO, "sigv4": SIGV4, "ops": OPS, "ink": INK}.items()
        ]

    def add(self, s: str) -> None:
        self.parts.append(s)

    def text(self, x, y, s, size=13, color=INK, weight="normal", anchor="middle") -> None:
        for i, line in enumerate(s.split("\n")):
            self.add(f'<text x="{x}" y="{y + i * (size + 4)}" font-family="{FONT}" font-size="{size}" fill="{color}" '
                     f'font-weight="{weight}" text-anchor="{anchor}">{escape(line)}</text>')

    def box(self, x, y, w, h, label, stroke, fill, dashed=False, icon=None, label_color=None, radius=10, width=1.6) -> None:
        dash = ' stroke-dasharray="7 5"' if dashed else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}" stroke="{stroke}" stroke-width="{width}"{dash}/>')
        tx = x + 14
        if icon:
            self.add(f'<image x="{x}" y="{y}" width="32" height="32" href="{_icon_uri(icon)}"/>')
            tx = x + 40
        self.text(tx, y + 21, label, size=13, color=label_color or stroke, weight="bold", anchor="start")

    def node(self, cx, cy, icon, label, size=64, sub_color=MUTED) -> None:
        self.add(f'<image x="{cx - size / 2}" y="{cy - size / 2}" width="{size}" height="{size}" href="{_icon_uri(icon)}"/>')
        title, *rest = label.split("\n")
        self.text(cx, cy + size / 2 + 18, title, size=13, color=INK, weight="bold")
        if rest:
            self.text(cx, cy + size / 2 + 36, "\n".join(rest), size=11.5, color=sub_color)

    def edge(self, pts, kind, label=None, lx=None, ly=None, dashed=False, dotted=False, width=2.2, badge=None, bx=None, by=None) -> None:
        color = {"flow": FLOW, "audio": AUDIO, "sigv4": SIGV4, "ops": OPS, "ink": INK}[kind]
        d = "M" + " L".join(f"{x},{y}" for x, y in pts)
        dash = ' stroke-dasharray="8 6"' if dashed else (' stroke-dasharray="2 5" stroke-linecap="round"' if dotted else "")
        self.add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}"{dash} marker-end="url(#arrow-{kind})"/>')
        if badge is not None:
            self.add(f'<circle cx="{bx}" cy="{by}" r="11" fill="{color}"/>')
            self.text(bx, by + 4.5, str(badge), size=12, color="#FFFFFF", weight="bold")
        if label:
            self.text(lx, ly, label, size=11.5, color=color, weight="bold" if not dotted else "normal",
                      anchor="start" if badge is not None else "middle")

    def svg(self) -> str:
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}">'
                f'<defs>{"".join(self.defs)}</defs><rect width="100%" height="100%" fill="#FFFFFF"/>{"".join(self.parts)}</svg>')


def legend(c: Canvas, x: int, y: int, items: list[tuple[str, str, str]]) -> None:
    c.add(f'<rect x="{x}" y="{y}" width="{len(items) * 230 + 20}" height="40" rx="8" fill="#F8F9FA" stroke="#E1E4E8"/>')
    for i, (kind, style, text) in enumerate(items):
        color = {"flow": FLOW, "audio": AUDIO, "sigv4": SIGV4, "ops": OPS}[kind]
        lx = x + 18 + i * 230
        dash = ' stroke-dasharray="8 6"' if style == "dashed" else (' stroke-dasharray="2 5" stroke-linecap="round"' if style == "dotted" else "")
        c.add(f'<line x1="{lx}" y1="{y + 20}" x2="{lx + 40}" y2="{y + 20}" stroke="{color}" stroke-width="2.4"{dash}/>')
        c.text(lx + 50, y + 24, text, size=12, color=INK, anchor="start")


def runtime_view() -> Canvas:
    c = Canvas(1640, 980)
    c.text(820, 48, "myBuddy  ·  Runtime architecture", size=26, weight="bold")
    c.text(820, 76, "Proof of concept  ·  Amazon Bedrock AgentCore + Amazon Nova 2.5 Sonic  ·  us-east-1", size=14, color=MUTED)

    # Outside AWS
    c.node(95, 440, "Res_Authenticated-User_48_Light.svg", "Student\ninvited user")
    c.node(265, 440, "Res_Client_48_Light.svg", "Web browser\nReact · Amplify JS v6\nmic 16 kHz · speaker 24 kHz")
    c.edge([(132, 440), (222, 440)], "flow", width=1.8)

    # AWS Cloud + Region
    c.box(390, 110, 1220, 770, "AWS Cloud", INK, "#FFFFFF", icon="AWS-Cloud-logo_32.svg", radius=4, width=2)
    c.box(415, 160, 1170, 700, "Region  us-east-1", "#00A4A6", "#FAFCFD", dashed=True, icon="Region_32.svg", label_color="#00838F", radius=4)

    # Groups
    c.box(445, 205, 270, 610, "Web & identity", "#DD344C", "#FFF7F9")
    c.box(790, 205, 430, 610, "Amazon Bedrock AgentCore Runtime (V2)", "#01A88D", "#F2FBF9")
    c.box(1290, 205, 270, 290, "Amazon Bedrock", "#01A88D", "#F2FBF9")
    c.box(1290, 545, 270, 270, "Operations", "#E7157B", "#FFF6FB")

    # Services
    c.node(640, 300, "Arch_AWS-Amplify_64.svg", "AWS Amplify Hosting\napp myBuddy · branch main")
    c.node(640, 640, "Arch_Amazon-Cognito_64.svg", "Amazon Cognito\nuser pool myBuddy\nusername sign-in\nadmin-created users")
    c.node(900, 440, "Arch_Amazon-Bedrock-AgentCore_64.svg", "Voice agent · myBuddyVoice\nWebSocket /ws · Cognito JWT authorizer\nsystem prompt · tools · turn buffer")
    c.node(1130, 660, "Arch_Amazon-Bedrock-AgentCore_64.svg", "Emotion (SER) · myBuddySer\nwav2vec2 + prosody\nIAM auth · /warmup hook")
    c.node(1425, 330, "Arch_Amazon-Nova_64.svg", "Amazon Nova 2.5 Sonic\nspeech-to-speech\nbidirectional stream")
    c.node(1425, 660, "Arch_Amazon-CloudWatch_64.svg", "Amazon CloudWatch\nlogs & metrics\nno transcripts or audio")

    # Request flow
    c.edge([(305, 412), (350, 412), (350, 300), (600, 300)], "flow", "load web app (HTTPS)", 458, 288, badge=1, bx=395, by=300)
    c.edge([(305, 470), (350, 470), (350, 640), (600, 640)], "flow", "sign in (SRP) → access token", 458, 628, badge=2, bx=395, by=640)
    c.edge([(305, 430), (860, 430)], "audio", "audio over WSS + access token", 640, 420, width=3, badge=3, bx=625, by=430)
    c.edge([(860, 452), (305, 452)], "audio", "voice reply + transcript", 640, 476, dashed=True, width=2.4, badge=6, bx=625, by=465)
    c.edge([(940, 425), (1180, 425), (1180, 330), (1385, 330)], "audio", "bidirectional audio stream", 1000, 413, width=3, badge=4, bx=985, by=425)
    c.edge([(940, 462), (1040, 462), (1040, 660), (1090, 660)], "sigv4", "InvokeAgentRuntime (SigV4)", 1058, 566, badge=5, bx=1040, by=562)
    c.text(1058, 584, "one call per user turn", size=11, color=SIGV4, anchor="start")
    c.edge([(880, 552), (880, 612), (684, 640)], "flow", "validate JWT", 760, 606, dotted=True, width=1.8)
    c.edge([(1170, 660), (1385, 660)], "ops", None, dotted=True, width=1.8)
    c.edge([(940, 455), (1250, 455), (1250, 640), (1385, 650)], "ops", "runtime logs", 1300, 520, dotted=True, width=1.8)

    legend(c, 420, 905, [("audio", "solid", "real-time audio (WSS / Sonic)"), ("flow", "solid", "web & identity"),
                         ("sigv4", "solid", "IAM-signed service call"), ("ops", "dotted", "operations")])
    return c


def deployment_view() -> Canvas:
    c = Canvas(1640, 700)
    c.text(820, 48, "myBuddy  ·  Deployment with AWS CDK", size=26, weight="bold")
    c.text(820, 76, "./infra/deploy.sh  →  stacks MyBuddyAuth, MyBuddyAgents, MyBuddyWeb  ·  us-east-1", size=14, color=MUTED)

    c.node(120, 400, "Res_Client_48_Light.svg", "Developer machine\nCDK app infra/\nDocker (linux/arm64)\nVite build of frontend/")
    c.box(300, 110, 1310, 560, "AWS Cloud", INK, "#FFFFFF", icon="AWS-Cloud-logo_32.svg", radius=4, width=2)
    c.box(325, 160, 1260, 490, "Region  us-east-1", "#00A4A6", "#FAFCFD", dashed=True, icon="Region_32.svg", label_color="#00838F", radius=4)

    c.box(360, 205, 250, 410, "CDK bootstrap assets", "#8C9AA8", "#F8F9FA")
    c.node(485, 300, "Arch_Amazon-Elastic-Container-Registry_64.svg", "Amazon ECR\nruntime images")
    c.node(485, 505, "Arch_Amazon-Simple-Storage-Service_64.svg", "Amazon S3\ntemplates · site zip")

    c.node(760, 400, "Arch_AWS-CloudFormation_64.svg", "AWS CloudFormation\nthree stacks, in order")

    c.box(930, 205, 300, 130, "1  Stack MyBuddyAuth", "#DD344C", "#FFF7F9")
    c.node(1080, 268, "Arch_Amazon-Cognito_64.svg", "", size=48)
    c.text(1080, 318, "Cognito user pool myBuddy + web client", size=11.5, color=MUTED)
    c.box(930, 355, 620, 130, "2  Stack MyBuddyAgents", "#01A88D", "#F2FBF9")
    c.node(1040, 418, "Arch_Amazon-Bedrock-AgentCore_64.svg", "", size=48)
    c.text(1040, 468, "AgentCore runtimes (V2)", size=11.5, color=MUTED)
    c.node(1290, 418, "Arch_AWS-Identity-and-Access-Management_64.svg", "", size=48)
    c.text(1290, 468, "least-privilege execution roles", size=11.5, color=MUTED)
    c.node(1470, 418, "Arch_Amazon-Nova_64.svg", "", size=48)
    c.text(1470, 468, "Nova Sonic access", size=11.5, color=MUTED)
    c.box(930, 505, 300, 130, "3  Stack MyBuddyWeb", "#DD344C", "#FFF7F9")
    c.node(1080, 568, "Arch_AWS-Amplify_64.svg", "", size=48)
    c.text(1080, 618, "Amplify app myBuddy · branch main", size=11.5, color=MUTED)

    c.edge([(170, 380), (240, 300), (445, 300)], "ops", "docker push", 260, 288, width=2)
    c.edge([(170, 420), (240, 505), (445, 505)], "ops", "asset upload", 260, 525, width=2)
    c.edge([(170, 400), (260, 400), (260, 400), (718, 400)], "ink", "cdk deploy", 600, 390, width=2.4)
    c.edge([(800, 385), (860, 270), (925, 270)], "flow", width=2)
    c.edge([(802, 418), (925, 418)], "audio", width=2)
    c.edge([(800, 418), (860, 568), (925, 568)], "flow", width=2)
    c.edge([(525, 300), (640, 300), (640, 345), (1015, 345), (1015, 392)], "ops", "images", 700, 337, dotted=True, width=1.8)
    c.edge([(525, 505), (640, 505), (640, 495), (1080, 495), (1080, 542)], "ops", "site zip", 700, 487, dotted=True, width=1.8)
    return c


def main() -> None:
    for name, canvas in (("mybuddy-architecture", runtime_view()), ("mybuddy-deployment", deployment_view())):
        svg_path = HERE / f"{name}.svg"
        svg_path.write_text(canvas.svg())
        if shutil.which("rsvg-convert"):
            subprocess.run(["rsvg-convert", "-z", "2", "-o", str(HERE / f"{name}.png"), str(svg_path)], check=True)
        print("wrote", svg_path.name)


if __name__ == "__main__":
    main()
