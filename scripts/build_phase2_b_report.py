"""Build editable Word report and diagram assets using the bundled Python runtime."""
from pathlib import Path
from copy import deepcopy
import html
import math
import re
from PIL import Image, ImageDraw, ImageFont
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.section import WD_SECTION_START
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/report2'
FIG = OUT / 'diagrams'
FIG.mkdir(parents=True, exist_ok=True)
BUILD = ROOT / 'build/report2'
BUILD.mkdir(parents=True, exist_ok=True)
FONT = 'C:/Windows/Fonts/arial.ttf'
BOLD = 'C:/Windows/Fonts/arialbd.ttf'

class Figure:
    def __init__(self, name, w, h, title):
        self.name, self.w, self.h = name, w, h
        self.im = Image.new('RGB', (w,h), '#ffffff')
        self.d = ImageDraw.Draw(self.im)
        self.svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">', '<rect width="100%" height="100%" fill="white"/>']
        self.text(title, 55, 35, 34, True)
    def text(self, value, x, y, size=25, bold=False, color='#172554'):
        self.d.text((x,y),value,font=ImageFont.truetype(BOLD if bold else FONT,size),fill=color)
        self.svg.append(f'<text x="{x}" y="{y+size*.85}" font-family="Arial, sans-serif" font-size="{size}" font-weight="{700 if bold else 400}" fill="{color}">{html.escape(value)}</text>')
    def line(self,x1,y1,x2,y2,color='#64748b',width=2,arrow=False):
        self.d.line((x1,y1,x2,y2),fill=color,width=width)
        self.svg.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{width}"/>')
        if arrow:
            a=math.atan2(y2-y1,x2-x1)
            points=[(x2,y2),(x2-14*math.cos(a-.45),y2-14*math.sin(a-.45)),(x2-14*math.cos(a+.45),y2-14*math.sin(a+.45))]
            self.d.polygon(points,fill=color)
            self.svg.append('<polygon points="'+' '.join(f'{x},{y}' for x,y in points)+f'" fill="{color}"/>')
    def box(self,x,y,w,h):
        self.d.rectangle((x,y,x+w,y+h),fill='#f8fafc',outline='#94a3b8',width=2)
        self.svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#f8fafc" stroke="#94a3b8" stroke-width="2"/>')
    def save(self):
        self.im.save(FIG / (self.name+'.png'))
        (FIG / (self.name+'.svg')).write_text('\n'.join(self.svg+['</svg>']),encoding='utf-8')

def sequence(name,title,lanes,steps):
    w=1600; h=210+len(steps)*82
    f=Figure(name,w,h,title)
    xs=[170+i*(1260/(len(lanes)-1)) for i in range(len(lanes))]
    for i,lane in enumerate(lanes):
        f.text(lane,xs[i]-100,110,27,True)
        f.line(xs[i],158,xs[i],h-30,'#cbd5e1')
    for i,(src,dst,label) in enumerate(steps):
        y=205+i*82
        if src==dst:
            f.box(xs[src]+12,y-15,450,53)
            f.text(f'{i+1}. {label}',xs[src]+25,y-6,23)
        else:
            f.line(xs[src],y+25,xs[dst],y+25,'#1d4ed8',2,True)
            f.text(f'{i+1}. {label}',min(xs[src],xs[dst])+18,y-11,24)
    f.save()

def figures():
    f=Figure('05_erd',1600,880,'PostgreSQL ERD — schema.sql')
    fields=[['users','id SERIAL PK','username VARCHAR(16) UNIQUE','password_hash TEXT (Bot: NULL)','elo INTEGER DEFAULT 1200','wins / losses / draws INTEGER','bot_wins / bot_losses / bot_draws','is_bot BOOLEAN','created_at TIMESTAMPTZ'],
            ['matches','id SERIAL PK','red_id INTEGER FK → users.id','yellow_id INTEGER FK → users.id','turn_time INTEGER DEFAULT 30','is_bot_match BOOLEAN','winner / reason CHECK','red_elo_delta / yellow_elo_delta','started_at / ended_at TIMESTAMPTZ'],
            ['match_moves','match_id INTEGER PK, FK','move_no SMALLINT PK (1…42)','col SMALLINT CHECK (0…6)','FK → matches.id','ON DELETE CASCADE']]
    for i,lines in enumerate(fields):
        x=50+i*515
        f.box(x,150,465,535)
        for j,line in enumerate(lines):f.text(line,x+18,174+j*53,29 if j==0 else 24,j==0)
    f.line(515,240,565,240,arrow=True)
    f.line(1030,240,1080,240,arrow=True)
    f.text('users 1 → N matches qua red_id và yellow_id',55,750,25)
    f.text('matches 1 → N match_moves · khóa ghép (match_id, move_no)',55,800,25)
    f.save()
    sequence('06_seq2_pvp','Sequence 2 — Vòng đời trận PvP',['Client Đỏ','Server C','PostgreSQL','Client Vàng'],[
        (0,1,'CHALLENGE'),(1,3,'CHALLENGED'),(3,1,'ACCEPT'),(1,2,'INSERT matches RETURNING id'),
        (2,1,'game_id'),(1,3,'OK ACCEPT → GAME_START'),(1,0,'GAME_START'),(0,1,'MOVE col'),
        (1,0,'OK MOVE col,row'),(1,3,'OPP_MOVE col,row'),(1,2,'Transaction: result + moves + ELO'),
        (2,1,'COMMIT OK'),(1,0,'GAME_OVER WIN'),(1,3,'GAME_OVER LOSS')])
    sequence('07_seq3_controls','Sequence 3 — Pause, đầu hàng và đấu lại',['Client Đỏ','Server C','PostgreSQL','Client Vàng'],[
        (0,1,'PAUSE_OFFER'),(1,3,'PAUSE_OFFERED'),(3,1,'PAUSE_ACCEPT'),(1,0,'PAUSED (gửi cả hai)'),
        (0,1,'RESUME'),(1,1,'Bù turn_start_time'),(1,3,'RESUMED (gửi cả hai)'),(3,1,'RESIGN'),
        (1,2,'Transaction: RESIGN + ELO'),(1,0,'GAME_OVER (gửi cả hai)'),(0,1,'REMATCH'),
        (1,3,'REMATCH_OFFERED'),(3,1,'REMATCH'),(1,2,'INSERT trận mới, đổi RED/YELLOW'),(1,0,'GAME_START (gửi cả hai)')])
    sequence('08_seq4_bot','Sequence 4 — Bot và bảo vệ ELO',['Người chơi','Server C','PostgreSQL'],[
        (0,1,'PLAY_BOT HARD'),(1,2,'INSERT matches (is_bot_match=true)'),(2,1,'game_id'),
        (1,0,'OK → GAME_START (human RED)'),(0,1,'MOVE col'),(1,0,'OK MOVE → OPP_MOVE'),
        (1,1,'Alpha-Beta: thiết kế ≤150 ms'),(1,2,'Kết thúc: lưu trận + moves + ELO'),
        (1,0,'GAME_OVER LOSS, elo_delta=0'),(0,1,'REMATCH'),(1,2,'INSERT trận mới, Bot RED'),
        (1,0,'OK → GAME_START → OPP_MOVE')])
    # Keep the exact Mermaid sources alongside the summary diagrams.
    source=(ROOT/'docs/report2/REPORT_2_PLAN.md').read_text(encoding='utf-8')
    for section,name in [('### 2.3','05_erd'),('#### Sơ đồ 2:','06_seq2_pvp'),('#### Sơ đồ 3:','07_seq3_controls'),('#### Sơ đồ 4:','08_seq4_bot')]:
        tail=source.split(section,1)[1]
        mermaid=re.search(r'```mermaid\s*\n(.*?)```',tail,re.S).group(1)
        (FIG/(name+'.mmd')).write_text(mermaid,encoding='utf-8')
    transcript=(OUT/'evidence/demo_transcript.txt').read_text(encoding='utf-8')
    board_lines=re.findall(r'^  ([.RY]{7})$',transcript,re.M)
    assert len(board_lines)==6
    f=Figure('09_demo_board',1400,1000,'Demo chạy thật — Engine C và ELO')
    f.text('Chuỗi cột: 0 → 6 → 1 → 6 → 2 → 5 → 3',65,100,29)
    for r,line in enumerate(board_lines):
        for c,piece in enumerate(line):
            x=95+c*100;y=205+r*100
            color={'R':'#ef4444','Y':'#facc15','.':'#e2e8f0'}[piece]
            f.d.ellipse((x,y,x+80,y+80),fill=color,outline='#94a3b8',width=2)
            f.svg.append(f'<circle cx="{x+40}" cy="{y+40}" r="40" fill="{color}" stroke="#94a3b8"/>')
    f.text('ĐỎ THẮNG',875,235,39,True,'#b91c1c')
    for i,line in enumerate(['CONNECT4 sau 7 nước','Đỏ: 1200 + 16 = 1216','Vàng: 1200 − 16 = 1184','Thua Bot HARD: Δ = 0']):f.text(line,875,315+i*66,28)
    f.text('Hình được vẽ từ bàn cờ trong log thực thi C; chưa phải GUI của thành viên C.',65,880,25)
    f.save()
    data=(OUT/'evidence/postgresql.txt').read_text(encoding='utf-8')
    f=Figure('10_postgresql_evidence',1600,850,'PostgreSQL thật — kết quả truy vấn psql')
    for i,line in enumerate(data.splitlines()[:19]):
        if line.strip()=='version':break
        if len(line)<130:
            f.d.text((65,110+i*31),line,font=ImageFont.truetype('C:/Windows/Fonts/consola.ttf',24),fill='#172554')
            f.svg.append(f'<text x="65" y="{130+i*31}" font-family="Consolas, monospace" font-size="24" fill="#172554" xml:space="preserve">{html.escape(line)}</text>')
    f.text('Ubuntu WSL · PostgreSQL 18.6 · role: ndhoang2005 · database: connect_four',65,745,25,True)
    f.text('Minh chứng dàn trang từ output psql; toàn bộ log nằm trong evidence/postgresql.txt.',65,795,23)
    f.save()

def report():
    d=Document()
    sec=d.sections[0]
    sec.page_width=Inches(8.5); sec.page_height=Inches(11)
    sec.top_margin=sec.bottom_margin=Inches(.65)
    sec.left_margin=sec.right_margin=Inches(.7)
    for name in ['Normal','Body Text']:
        d.styles[name].font.name='Arial';d.styles[name].font.size=Pt(11)
        d.styles[name].paragraph_format.space_after=Pt(7)
    for name in ['Title','Heading 1','Heading 2']:
        d.styles[name].font.name='Arial';d.styles[name].font.color.rgb=RGBColor(0,0,0)
    def clean_styles(doc):
        for name in ['Title','Heading 1','Heading 2','Normal','Body Text']:
            style=doc.styles[name]
            for bdr in list(style.element.iter(qn('w:pBdr'))):bdr.getparent().remove(bdr)
            fonts=style.element.get_or_add_rPr().get_or_add_rFonts()
            for key in list(fonts.attrib):
                if key.endswith('Theme'):del fonts.attrib[key]
            for key in ['ascii','hAnsi','eastAsia','cs']:fonts.set(qn('w:'+key),'Arial')
    clean_styles(d)
    def p(t):d.add_paragraph(t)
    def heading(t):d.add_heading(t,1)
    def img(name,w=7.0):d.add_picture(str(FIG/(name+'.png')),width=Inches(w))
    def page():d.add_page_break()
    d.add_heading('Thiết kế hệ thống Phase 2 phần B',0)
    p('Connect Four Online • Nhóm 11 • Nguyễn Đức Hoàng 20235938 • 29/11/2026')
    p('Phần này trình bày hợp đồng module C, mô hình dữ liệu, vòng đời trận đấu và thuật toán thuộc trách nhiệm thành viên B. Prototype đã kiểm tra được 5 header, PostgreSQL thật, engine bàn cờ và ELO; tích hợp trận đấu đầy đủ thuộc giai đoạn tiếp theo.')
    heading('Mô hình dữ liệu PostgreSQL')
    img('05_erd')
    p('users lưu người chơi và ba tài khoản Bot. matches tham chiếu users qua red_id và yellow_id. match_moves dùng khóa chính ghép (match_id, move_no); khi xóa trận, các nước đi được xóa theo ON DELETE CASCADE.')
    p('Schema có chỉ mục (red_id, ended_at DESC) và (yellow_id, ended_at DESC) phục vụ HISTORY. winner, reason, move_no và col có CHECK như trong database/schema.sql; quy tắc username và turn_time còn được kiểm tra ở tầng ứng dụng.')
    page();heading('Vòng đời trận đấu PvP')
    p('Server giữ quyền quyết định bàn cờ. Sau ACCEPT, server tạo bản ghi matches để lấy game_id trước khi gửi OK và GAME_START. Nếu DB thất bại, trả ERR 500 và giữ nguyên trạng thái trước khi bắt đầu trận.')
    img('06_seq2_pvp',6.6)
    p('Nước đi kết thúc ván vẫn giữ thứ tự OK MOVE → OPP_MOVE → GAME_OVER. Thiết kế lưu kết quả, toàn bộ match_moves và cập nhật ELO trong một transaction. Sơ đồ này mô tả hợp đồng thiết kế; match.c chưa được triển khai.')
    page();heading('Tạm dừng đầu hàng và đấu lại')
    p('Tạm dừng chỉ có hiệu lực khi đối thủ chấp nhận, tối đa 60 giây. Khi RESUME, cộng thời gian đã dừng vào turn_start_time để đồng hồ không tính khoảng dừng. REMATCH tạo trận mới, giữ turn_time và đổi màu hai bên.')
    img('07_seq3_controls',6.5)
    p('Khi EOF hoặc không nhận heartbeat trong 45 giây, thiết kế xử người mất kết nối thua DISCONNECT. Bot khi cầm RED phải đi ngay sau GAME_START. Khi tạo trận lỗi, không gửi OK rồi mới gửi ERR cho cùng yêu cầu.')
    page();heading('Thiết kế Bot và chính sách ELO')
    p('PLAY_BOT chọn EASY, MEDIUM hoặc HARD. Minimax kết hợp Alpha-Beta dự kiến giới hạn khoảng 150 ms mỗi nước; đây là mục tiêu cần benchmark khi ai_bot.c được triển khai, chưa phải kết quả đo.')
    img('08_seq4_bot',6.6)
    p('Tài khoản Bot có ELO cố định 800, 1200 và 1600. Điểm người chơi sau trận Bot áp dụng max(0, điểm ELO thô), vì vậy không bị trừ ELO khi thua. Các thống kê vs Bot được tách khỏi thống kê PvP.')
    page();heading('Hợp đồng module và thuật toán đã chạy')
    for text in [
        'database.h: DBContext, quản lý kết nối libpq, tài khoản, tạo và kết thúc trận, lịch sử và replay. Header dùng forward declaration PGconn để giảm phụ thuộc.',
        'game_engine.h: khởi tạo bàn 6×7, thả quân, kiểm tra thắng/hòa và xuất SYNC. Đã có game_engine.c cùng unit test.',
        'elo.h: xác suất kỳ vọng, tính ELO PvP và ELO khi đấu Bot. Đã có elo.c cùng unit test.',
        'ai_bot.h: bot_choose_move(board, bot_color, difficulty). Hiện là hợp đồng cho giai đoạn triển khai Bot.',
        'match.h: tạo trận PvP/Bot, xử lý lệnh, rematch, disconnect và timer. Hiện là hợp đồng cho giai đoạn tích hợp.']:p(text)
    p('Quan hệ module: main → network → lobby → match; match sử dụng game_engine, elo, ai_bot và database. Dữ liệu đã có gồm ClientConn, ClientSession, ProtocolBoardState, ProtocolMatchControls; struct Match hoàn chỉnh sẽ được bổ sung trong match.c.')
    p('Engine kiểm tra bốn hướng từ quân vừa thả: ngang, dọc và hai đường chéo; đếm tối đa ba ô mỗi phía. row=0 là đáy trong RAM, nhưng SYNC xuất hàng đỉnh trước. Các ca kiểm thử gồm thắng bốn hướng, cột đầy, bàn hòa và hướng xuất SYNC.')
    p('ELO dùng K=32. Xác suất kỳ vọng được tính theo chênh lệch rating với thang 400; điểm mới cộng phần làm tròn của 32 nhân chênh lệch giữa kết quả thực tế và xác suất kỳ vọng. Hai người cùng 1200: người thắng +16, người thua −16.')
    img('09_demo_board',6.0)
    page();heading('Minh chứng và cách chạy lại demo')
    img('10_postgresql_evidence')
    p('Môi trường đã kiểm chứng: Ubuntu WSL 2, GCC, PostgreSQL 18.6. Tài liệu gốc minh họa PostgreSQL 16; schema hiện tại đã chạy trên bản 18.6 được cung cấp bởi Ubuntu của máy này.')
    p('Chạy tại thư mục gốc repo trong Ubuntu: python3 scripts/demo_phase2_b.py. Trên Windows, nhấp đúp Demo-Phase2-B.cmd. Script build C, chạy test, truy vấn DB, minh họa thắng/ELO và kiểm tra PING qua socket TCP thật.')
    p('Kết quả: toàn bộ unit test hiện có vượt qua; ba bảng và ba Bot được tạo; Đỏ thắng sau 7 nước; ELO +16/−16; PING trả OK đúng id. Bản ghi minh họa quan hệ DB được tạo trong transaction rồi ROLLBACK, không giữ dữ liệu trận giả.')
    p('Giới hạn prototype: database.c, match.c, ai_bot.c và GUI chơi đầy đủ chưa triển khai. Server hiện dùng các hàm DB/auth và match giả lập trong lobby.c. PostgreSQL được kiểm tra độc lập bằng psql; chưa tuyên bố server đã tích hợp DB thật.')
    p('Nguồn nội bộ: PLAN.md mục 3.2; REPORT_2_PLAN.md mục 2.3–2.4; database/schema.sql; server_c/protocol.h; evidence/demo_transcript.txt. Sơ đồ PNG/SVG là bản tóm tắt; file Mermaid .mmd đi kèm giữ nguyên đặc tả đầy đủ.')
    d.save(OUT/'Phase2_B_Report.docx')
    backup=BUILD/'Group11_before_phase2_b.docx'
    if not backup.exists():backup.write_bytes((ROOT/'docs/reports/Group11.docx').read_bytes())
    combined=Document(backup)
    combined.add_section(WD_SECTION_START.NEW_PAGE)
    # Namespace appended report styles to preserve the original proposal formatting.
    style_map={d.styles[n].style_id:'Phase2B_'+d.styles[n].style_id for n in ['Title','Heading 1','Heading 2','Normal','Body Text']}
    for name in ['Title','Heading 1','Heading 2','Normal','Body Text']:
        copied=deepcopy(d.styles[name].element)
        copied.set(qn('w:styleId'),style_map[d.styles[name].style_id])
        copied.attrib.pop(qn('w:default'),None)
        copied.find(qn('w:name')).set(qn('w:val'),'Phase 2 B '+name)
        for node in copied:
            if node.tag in [qn('w:basedOn'),qn('w:next')]:
                old=node.get(qn('w:val'))
                if old in style_map:node.set(qn('w:val'),style_map[old])
        combined.styles.element.append(copied)
    body=combined.element.body
    body.replace(body.sectPr,deepcopy(d.element.body.sectPr))
    for child in d.element.body:
        if child.tag.endswith('sectPr'):continue
        # Copy embedded-image relationships explicitly into the destination package.
        el=deepcopy(child)
        for para in el.iter(qn('w:p')):
            pp=para.find(qn('w:pPr'))
            if pp is None:
                pp=OxmlElement('w:pPr');para.insert(0,pp)
            ps=pp.find(qn('w:pStyle'))
            if ps is None:
                ps=OxmlElement('w:pStyle');pp.insert(0,ps)
            old=ps.get(qn('w:val'),'Normal')
            ps.set(qn('w:val'),style_map.get(old,style_map['Normal']))
        for node in el.iter():
            for attr,value in list(node.attrib.items()):
                if attr.endswith('}embed'):
                    image_part=d.part.related_parts[value]
                    from io import BytesIO
                    rid,_=combined.part.get_or_add_image(BytesIO(image_part.blob))
                    node.set(attr,rid)
        body.insert(len(body)-1,el)
    combined.save(ROOT/'docs/reports/Group11.docx')

if __name__=='__main__':
    figures();report()
    print('Built Phase2_B_Report.docx, appended Group11.docx and 6 SVG/PNG diagram pairs.')
