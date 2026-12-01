#!/usr/bin/env python3
"""Build one Master's programme page per field from Data/*.docx.

Usage: python scripts/build_masters_pages.py
Writes masters-<slug>.html next to masters.html. Re-run after editing the .docx files.
"""
import glob, html, os, re, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "Data")

SLUGS = {1: "pediatric", 2: "psychiatric", 3: "community", 4: "infection", 5: "administration",
         6: "midwifery", 7: "adult-gerontological", 8: "gerontological-np", 9: "occupational-health",
         10: "international"}
# the docx for 3 is community NP, 7 is adult & gerontological, 8 is gerontological NP
TITLE = re.compile(r"^(ศาสตราจารย์|รองศาสตราจารย์|ผู้ช่วยศาสตราจารย์|อาจารย์|Prof|Assoc|Asst)")
esc = html.escape


def paragraphs(path):
    x = zipfile.ZipFile(path).read("word/document.xml").decode("utf8")
    out = []
    for p in re.findall(r"<w:p(?: [^>]*)?>.*?</w:p>", x, flags=re.S):
        t = html.unescape("".join(re.findall(r"<w:t(?: [^>]*)?>(.*?)</w:t>", p, flags=re.S)))
        t = re.sub(r"\s+", " ", t).strip()
        if t:
            out.append(t)
    return out


def find(lines, pred, start=0):
    for i in range(start, len(lines)):
        if pred(lines[i]):
            return i
    return len(lines)


def numbered(lines, pat):
    items = []
    for ln in lines:
        if re.fullmatch(pat, ln):
            items.append("")
        elif items:
            items[-1] = (items[-1] + " " + ln).strip()
    return [i for i in items if i]


def parse(path):
    L = paragraphs(path)
    d = {}
    plan_i = find(L, lambda s: s.startswith("แผนการศึกษาและการฝึก"))
    head = L[:plan_i]
    intl = "นานาชาติ" in head[0]
    th_parts, en_parts, year = [], [], ""
    for s in head:
        m = re.search(r"หลักสูตรปรับปรุง.*", s)
        if m:
            year = m.group(0)
            s = s[:m.start()].strip()
        if not s:
            continue
        (en_parts if re.match(r"^[A-Za-z]", s) or (en_parts and not re.search("[ก-๙]", s)) else th_parts).append(s)
    d.update(intl=intl, th=" ".join(th_parts), en=" ".join(en_parts), year=year)

    # credits blocks
    blocks, cur = [], None
    fee_i = find(L, lambda s: s == "ค่าธรรมเนียมการศึกษา")
    for i, s in enumerate(L[plan_i:fee_i], plan_i):
        if s.startswith("จำนวนหน่วยกิตรวม"):
            cur = {"total": re.search(r"\d+", s).group(0), "items": [], "branch": None}
            if intl:
                b = [x for x in L[max(plan_i, i - 2):i] if x.startswith("แขนงวิชา") or x.startswith("Branch")]
                cur["branch"] = (b[0].replace("แขนงวิชา", ""), b[1].replace("Branch", "")) if len(b) >= 2 else ("", "")
            blocks.append(cur)
        elif cur is not None and "หน่วยกิต" in s and "บาท" not in s:
            cur["items"].append(s.strip())
    # a block contains an independent-study line => plan 3
    d["blocks"] = blocks

    # fees
    fee_end = find(L, lambda s: s.startswith("คุณสมบัติและการสมัคร"), fee_i)
    d["fee_note"] = next((s for s in L[:fee_end] if s.startswith("หมายเหตุ")), "")
    d["fees"] = re.findall(r"^[•]\s*([\d,]+)$", "\n".join(L[:fee_i]), flags=re.M)
    seg = L[fee_i:fee_end]
    rows = []
    for i, s in enumerate(seg):
        if s.startswith("แผน "):
            nxt = seg[i + 1:i + 6]
            if intl:
                nums = [x for x in nxt if re.fullmatch(r"[\d,]+", x)][:3]
                names = [x for x in nxt if not re.fullmatch(r"[\d,]+", x)][:2]
                rows.append((s, names, nums))
            else:
                rows.append((s, [], nxt[:3]))
    d["fee_rows"] = rows

    # qualifications
    q0 = find(L, lambda s: s in ("คุณสมบัติของผู้เข้าศึกษา", "Applicant qualifications"))
    q1 = find(L, lambda s: s in ("เอกสารสำหรับการรับสมัคร", "Application documents"), q0)
    quals, label, buf = [], None, []
    for s in L[q0 + 1:q1]:
        if s.startswith("หลักสูตร แผน") or s.startswith("Major "):
            if label is not None:
                quals.append((label, numbered(buf, r"\d+\)")))
            label, buf = s, []
        else:
            buf.append(s)
    if label is None:
        label = ""
    quals.append((label, numbered(buf, r"\d+\)")))
    d["quals"] = quals

    # documents
    s0 = find(L, lambda s: s in ("เอกสารเฉพาะสาขาวิชา", "Program-specific documents"), q1)
    f0 = find(L, lambda s: s.startswith("เอกสารที่ต้องส่งคณะ") or s.startswith("Documents required"), s0)
    c0 = find(L, lambda s: s.startswith("คณะกรรมการบริหารหลักสูตร"), f0)
    d["docs_general"] = numbered(L[q1 + 1:s0], r"\d+\.")
    d["docs_faculty"] = numbered(L[f0 + 1:c0], r"\d+\.")

    # committee
    # Lines are either split (title / name / role) or one line per person, so
    # join everything and cut at each role keyword.
    text = " ".join(L[c0 + 1:])
    role = r"(ประธานกรรมการ|กรรมการและผู้ช่วยเลขานุการ|กรรมการและเลขานุการ|กรรมการ|ผู้ช่วยเลขานุการ|เลขานุการ)"
    people, pos = [], 0
    for m in re.finditer(role, text):
        seg = text[pos:m.start()].strip()
        pos = m.end()
        t = re.match(r"^((?:ศาสตราจารย์|รองศาสตราจารย์|ผู้ช่วยศาสตราจารย์|อาจารย์)(?:\s*ร\.ต\.อ\.หญิง)?(?:\s*ดร\.)?)\s*(.+)$", seg)
        people.append((t.group(1), t.group(2), m.group(1)) if t else ("", seg, m.group(1)))
    d["committee"] = people
    return d


ROLE_EN = {"ประธานกรรมการ": "Program Chair", "กรรมการ": "Program Committee",
           "กรรมการและเลขานุการ": "Committee Member and Secretary", "เลขานุการ": "Secretary",
           "ผู้ช่วยเลขานุการ": "Assistant Secretary",
           "กรรมการและผู้ช่วยเลขานุการ": "Committee Member and Assistant Secretary"}
TITLE_EN = {"ศาสตราจารย์": "Prof.", "รองศาสตราจารย์": "Assoc. Prof.", "ผู้ช่วยศาสตราจารย์": "Asst. Prof.",
            "อาจารย์": "Lecturer", "ดร.": "Dr.", "ร.ต.อ.หญิง": "Pol. Capt."}


def known_members():
    """Photo + English name for people already shown on doctoral.html, keyed by Thai name."""
    src = open(os.path.join(ROOT, "doctoral.html"), encoding="utf8").read()
    out = {}
    for m in re.finditer(r'<li class="phd-member">(.*?)</li>', src, flags=re.S):
        b = m.group(1)
        img = re.search(r'<img src="([^"]+)"', b)
        name = re.search(r'phd-member-name" data-th="([^"]+)" data-en="([^"]+)"', b)
        if name:
            out[name.group(1).strip()] = (img.group(1) if img else "", html.unescape(name.group(2)))
    return out


def title_en(t):
    for k in sorted(TITLE_EN, key=len, reverse=True):
        t = t.replace(k, TITLE_EN[k] + " ")
    return re.sub(r"\s+", " ", t).strip()


EXTRA_PHOTOS = {"จุฑามาศ": "Jutamas.jpg", "เนตรทอง": "Nethong.jpg", "พิมพาภรณ์": "Pimpaporn.jpg",
                "พัชรี": "Patcharee.jpg", "นันทรัตน์": "Nantarat.jpg", "ณัฎฐณิชา": "Nuttanicha.jpg",
                "ฐิติมา": "Thitima.jpg"}


def committee_html(people):
    known = known_members()
    cards = []
    for t, n, r in people:
        photo, name_en = known.get(n.strip(), ("", n))
        if not photo:
            f = EXTRA_PHOTOS.get(n.split()[0]) if n.split() else None
            if f:
                photo = "image/Committee/" + f
        img = f'<img src="{esc(photo)}" alt="" loading="lazy" onerror="this.remove()">' if photo else ""
        cards.append(
            '<li class="phd-member">'
            f'<figure class="phd-photo">{img}</figure><div>'
            f'<p class="phd-member-title" data-th="{esc(t)}" data-en="{esc(title_en(t))}">{esc(t)}</p>'
            f'<p class="phd-member-name" data-th="{esc(n)}" data-en="{esc(name_en)}">{esc(n)}</p>'
            f'<p class="phd-member-role" data-th="{esc(r)}" data-en="{esc(ROLE_EN.get(r, r))}">{esc(r)}</p>'
            '</div></li>')
    return f'<ul class="phd-committee reveal">{"".join(cards)}</ul>'


ITEM_EN = {"กระบวนวิชาบังคับ": "Required courses", "กระบวนวิชาเลือก": "Elective courses",
           "วิทยานิพนธ์": "Thesis", "การค้นคว้าอิสระ": "Independent study"}
ITEM_ICON = {"กระบวนวิชาบังคับ": "i-book", "กระบวนวิชาเลือก": "i-doc",
             "วิทยานิพนธ์": "i-cap", "การค้นคว้าอิสระ": "i-cap"}


def plan_cards(d):
    out = []
    for idx, b in enumerate(d["blocks"]):
        plan3 = any("ค้นคว้าอิสระ" in x for x in b["items"])
        label = "แผน 3" if plan3 else "แผน 2"
        sub_th = "แบบวิชาชีพ" if plan3 else "แบบวิชาการ"
        sub_en = "Professional" if plan3 else "Academic"
        if b["branch"]:
            sub_th += f' · แขนงวิชา{b["branch"][0]}'
            sub_en += f' · {b["branch"][1]}'
        rows = []
        for x in b["items"]:
            m = re.match(r"^(.*?)\s*(ไม่น้อยกว่า)?\s*(\d+)\s*หน่วยกิต", x)
            name, atleast, num = m.group(1).strip(), m.group(2), m.group(3)
            en = ITEM_EN.get(name, name)
            if atleast:
                num_html = f'<b>{num}</b>'
                name_th, name_en = f"{name} (ไม่น้อยกว่า)", f"{en} (at least)"
            else:
                num_html, name_th, name_en = f"<b>{num}</b>", name, en
            rows.append(
                f'<li><svg class="phd-i" aria-hidden="true"><use href="#{ITEM_ICON.get(name, "i-doc")}"/></svg>'
                f'<span data-th="{esc(name_th)}" data-en="{esc(name_en)}">{esc(name_th)}</span>{num_html}'
                f'<small data-th="หน่วยกิต" data-en="credits">หน่วยกิต</small></li>')
        fee = ""
        if idx < len(d["fee_rows"]):
            nums = d["fee_rows"][idx][2]
            if d["intl"]:
                total = nums[0] if nums else ""
            else:
                row = next((r for r in d["fee_rows"] if r[0].startswith(label)), None)
                total = row[2][0] if row and row[2] and row[2][0] not in ("-", "") else ""
            if total:
                fee = (f'<div class="phd-plan-fee"><svg class="phd-i" aria-hidden="true"><use href="#i-coins"/></svg><div>'
                       f'<span data-th="ค่าธรรมเนียมตลอดหลักสูตร (บาท)" data-en="Total program fees (THB)">ค่าธรรมเนียมตลอดหลักสูตร (บาท)</span>'
                       f'<b>{esc(total)}</b></div></div>')
        out.append(
            f'<article class="phd-plan phd-c-o reveal" id="plan-{idx + 1}">'
            f'<header class="phd-plan-head"><span class="phd-plan-icon"><svg class="phd-i" aria-hidden="true"><use href="#i-cap"/></svg></span>'
            f'<div><h3 data-th="{label}" data-en="Plan {label[-1]}">{label}</h3>'
            f'<p data-th="{esc(sub_th)}" data-en="{esc(sub_en)}">{esc(sub_th)}</p></div>'
            f'<a class="phd-plan-go" href="#admission" aria-label="Admission"><svg class="phd-i" aria-hidden="true"><use href="#i-chev"/></svg></a></header>'
            f'<p class="phd-plan-total"><b>{b["total"]}</b><span data-th="หน่วยกิต" data-en="Credits">หน่วยกิต</span></p>'
            f'<p class="phd-plan-label" data-th="จำนวนหน่วยกิตรวมตลอดหลักสูตร" data-en="Total credits">จำนวนหน่วยกิตรวมตลอดหลักสูตร</p>'
            f'<ul class="phd-plan-rows">{"".join(rows)}</ul>{fee}</article>')
    return "".join(out)


def fee_table(d):
    rows = []
    for n, (plan, names, nums) in enumerate(d["fee_rows"], 1):
        offered = bool(nums) and nums[0] not in ("-", "")
        label = esc(plan) + (f' · {esc(names[0])}' if names else "")
        if offered:
            cells = f"<td>{esc(nums[0])}</td><td>{esc(nums[1])}</td><td>{esc(nums[2])}</td>"
        else:
            cells = '<td colspan="3" data-th="ไม่เปิดรับในหลักสูตรนี้" data-en="Not offered in this program">ไม่เปิดรับในหลักสูตรนี้</td>'
        rows.append(f"<tr><td>{n}.</td><td>{label}</td>{cells}</tr>")
    note = ""
    if d["fee_note"]:
        note = (f'<p class="phd-fee-note" data-th="{esc(d["fee_note"])}" '
                f'data-en="Note: International students are subject to an additional international student fee of THB 20,000 per semester">'
                f'{esc(d["fee_note"])}</p>')
    return (
        '<div class="phd-fee reveal" id="fees"><div class="phd-fee-head">'
        '<span class="phd-fee-icon"><svg class="phd-i" aria-hidden="true"><use href="#i-coins"/></svg></span>'
        '<h3 data-th="ค่าธรรมเนียมการศึกษา" data-en="Tuition Fee (Thai Baht)">ค่าธรรมเนียมการศึกษา</h3>'
        f'{note}</div><div class="phd-table-wrap"><table><thead><tr>'
        '<th data-th="ลำดับ" data-en="No.">ลำดับ</th>'
        '<th data-th="แผนการศึกษา" data-en="Study Plan">แผนการศึกษา</th>'
        '<th data-th="ค่าธรรมเนียมตลอดหลักสูตร" data-en="Total Program Fees">ค่าธรรมเนียมตลอดหลักสูตร</th>'
        '<th data-th="จำนวนภาคการศึกษาปกติ" data-en="Number of Regular Semesters">จำนวนภาคการศึกษาปกติ</th>'
        '<th data-th="ค่าธรรมเนียมต่อภาคการศึกษาปกติ" data-en="Fee per Regular Semester">ค่าธรรมเนียมต่อภาคการศึกษาปกติ</th>'
        f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div></div>')


def quals_html(d):
    out = []
    for label, items in d["quals"]:
        if not items:
            continue
        lis = "".join(f"<li>{esc(x)}</li>" for x in items)
        out.append(
            f'<details class="ug-round" open><summary><svg class="dg-i dg-sum-i" aria-hidden="true"><use href="#i-doc"/></svg>'
            f'<span>{esc(label or "คุณสมบัติของผู้เข้าศึกษา")}</span></summary><ol>{lis}</ol></details>')
    return "".join(out)


def docs_html(d, intl):
    g = "".join(f"<li>{esc(x)}</li>" for x in d["docs_general"])
    f = "".join(f"<li>{esc(x)}</li>" for x in d["docs_faculty"])
    return (
        '<div class="mp-docs">'
        f'<details class="ug-round" open><summary><svg class="dg-i dg-sum-i" aria-hidden="true"><use href="#i-doc"/></svg>'
        f'<span data-th="เอกสารสำหรับการรับสมัคร" data-en="Application documents">เอกสารสำหรับการรับสมัคร</span></summary><ol>{g}</ol></details>'
        f'<details class="ug-round" open><summary><svg class="dg-i dg-sum-i" aria-hidden="true"><use href="#i-doc"/></svg>'
        f'<span data-th="เอกสารเฉพาะสาขาวิชา (ส่งคณะ)" data-en="Program-specific documents (submit to the Faculty)">เอกสารเฉพาะสาขาวิชา (ส่งคณะ)</span></summary><ol>{f}</ol></details>'
        '</div>')


def sprite():
    src = open(os.path.join(ROOT, "masters.html"), encoding="utf8").read()
    m = re.search(r"<svg width=\"0\" height=\"0\".*?</svg>", src, flags=re.S)
    return m.group(0)


def page(n, d, svg):
    th, en = d["th"], d["en"]
    short_th = re.sub(r"^หลักสูตรพยาบาลศาสตรมหาบัณฑิต\s*", "", th) or "หลักสูตรนานาชาติ"
    short_en = re.sub(r"^Master of Nursing Science Program( in)?\s*", "", en) or "International Program"
    short_en = re.sub(r"^\(|\)$", "", short_en)
    def split(txt, pat):
        m = re.match(pat, txt)
        return (m.group(1), m.group(2).strip(" ()")) if m else ("", txt)
    sub_th, main_th = split(th, r"^(หลักสูตรพยาบาลศาสตรมหาบัณฑิต)\s*(.*)$")
    sub_en, main_en = split(en, r"^(Master of Nursing Science Program(?: in)?)\s*(.*)$")
    desc = f"{th} {d['year']} คณะพยาบาลศาสตร์ มหาวิทยาลัยเชียงใหม่"
    title = f"{short_th} | ปริญญาโท คณะพยาบาลศาสตร์ มช."
    nplans = len(d["blocks"])
    return f'''<!doctype html>
<html lang="th">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <meta name="theme-color" content="#F16422" />
    <meta name="description" content="{esc(desc)}" />
    <title>{esc(title)}</title>
    <link rel="preconnect" href="https://fonts.googleapis.com" />
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
    <link href="https://fonts.googleapis.com/css2?family=Kanit:wght@300;400;500;600;700&display=swap" rel="stylesheet" />
    <link rel="stylesheet" href="styles.css" />
    <link rel="stylesheet" href="experience.css" />
    <link rel="stylesheet" href="program-pages.css" />
    <link rel="stylesheet" href="campaign.css?v=20261026-7" />
    <link rel="stylesheet" href="brand.css?v=20261027-5" />
    <link rel="stylesheet" href="undergraduate.css?v=20261026-1" />
    <link rel="stylesheet" href="levels.css?v=20261024-1" />
    <link rel="stylesheet" href="scholarship.css?v=20261027-4" />
    <link rel="stylesheet" href="degree-ui.css?v=20261027-35" />
    <link rel="stylesheet" href="doctoral.css?v=20261029-1" />
    <link rel="stylesheet" href="masters-program.css?v=20261201-8" />
    <script defer src="components.js?v=20261130-1"></script>
    <script defer src="script.js?v=20261026-11"></script>
  </head>
  <body class="degree-page level-ma ug-page mp-page" data-desc-th="{esc(desc)}" data-desc-en="{esc(en)} (revised {esc(d['year'])}), Faculty of Nursing, Chiang Mai University" data-title-th="{esc(title)}" data-title-en="{esc(short_en)} | Master’s, Faculty of Nursing, CMU">
    <div class="reading-progress" aria-hidden="true"></div>
    <a class="skip-link" href="#main-content" data-th="ข้ามไปยังเนื้อหาหลัก" data-en="Skip to main content">ข้ามไปยังเนื้อหาหลัก</a>
    {svg}
    <header class="site-header"></header>

    <main id="main-content">
      <section class="degree-hero mp-hero">
        <div class="container degree-hero-grid">
          <div class="reveal">
            <div class="degree-breadcrumb"><a href="index.html"><svg class="dg-crumb-i" aria-hidden="true"><use href="#i-home"/></svg><span data-th="หน้าแรก" data-en="Home">หน้าแรก</span></a><span>/</span><a href="masters.html#fields"><span data-th="ปริญญาโท" data-en="Master's Degree">ปริญญาโท</span></a><span>/</span><span data-th="{esc(short_th)}" data-en="{esc(short_en)}">{esc(short_th)}</span></div>
            <h2 class="mp-h1-sub" data-th="{esc(sub_th)}" data-en="{esc(sub_en)}">{esc(sub_th)}</h2>
            <h3 class="mp-h1-main" data-th="{esc(main_th)}" data-en="{esc(main_en)}">{esc(main_th)}</h3>
            <p class="degree-lede" data-th="{esc(d['year'])}" data-en="Revised curriculum, B.E. 2570">{esc(d['year'])}</p>
            <div class="degree-actions dg-actions">
              <a class="dg-btn dg-btn-main" href="#plans"><span data-th="แผนการศึกษา" data-en="Study plans">แผนการศึกษา</span><span class="dg-btn-go"><svg class="dg-i" aria-hidden="true"><use href="#i-chev"/></svg></span></a>
              <a class="dg-btn dg-btn-ghost" href="#fees"><span data-th="ค่าธรรมเนียม" data-en="Tuition fees">ค่าธรรมเนียม</span><svg class="dg-i dg-btn-chev" aria-hidden="true"><use href="#i-chev"/></svg></a>
              <a class="dg-btn dg-btn-ghost" href="#admission"><span data-th="การรับสมัคร" data-en="Admission">การรับสมัคร</span><svg class="dg-i dg-btn-chev" aria-hidden="true"><use href="#i-chev"/></svg></a>
              <a class="dg-btn dg-btn-ghost" href="masters.html#fields"><span data-th="← ทุกสาขาวิชา" data-en="← All fields">← ทุกสาขาวิชา</span></a>
            </div>
          </div>
        </div>
      </section>

      <section class="ug-section ug-section-tint" id="plans">
        <div class="container">
          <div class="ug-heading reveal"><h2 data-th="แผนการศึกษาและการฝึก" data-en="Study plans and training">แผนการศึกษาและการฝึก</h2></div>
          <div class="phd-plans mp-plans mp-plans-{max(nplans, 1)}">{plan_cards(d)}</div>
          {fee_table(d)}
        </div>
      </section>

      <section class="ug-section" id="admission">
        <div class="container">
          <div class="ug-heading ug-heading-row reveal">
            <h2 data-th="คุณสมบัติและการสมัคร" data-en="Qualifications and application">คุณสมบัติและการสมัคร</h2>
            <p class="ug-note"><span data-th="รายละเอียดการรับสมัคร:" data-en="Admission details:">รายละเอียดการรับสมัคร:</span> <a href="https://admission.reg.cmu.ac.th/gpas/" target="_blank" rel="noopener">admission.reg.cmu.ac.th/gpas ↗</a></p>
          </div>
          <div class="mp-admission">
            <div>{quals_html(d)}</div>
            <div>{docs_html(d, d['intl'])}</div>
          </div>
        </div>
      </section>

      <section class="ug-section ug-section-tint" id="committee">
        <div class="container">
          <div class="ug-heading reveal"><h2 data-th="คณะกรรมการบริหารหลักสูตร" data-en="Program Committee">คณะกรรมการบริหารหลักสูตร</h2></div>
          {committee_html(d['committee'])}
          <p class="mp-contact"><span data-th="ติดต่อฝ่ายรับเข้าศึกษาหลักสูตรบัณฑิตศึกษา:" data-en="Graduate admissions:">ติดต่อฝ่ายรับเข้าศึกษาหลักสูตรบัณฑิตศึกษา:</span> <a href="tel:+6653936065">0-5393-6065 ต่อ 23, 25</a> · <a href="mailto:gradnurse.foncmu@gmail.com">gradnurse.foncmu@gmail.com</a></p>
        </div>
      </section>
    </main>

    <footer class="site-footer"></footer>
  </body>
</html>
'''


VOID = {"meta", "link", "img", "br", "hr", "input", "use", "path", "circle", "rect"}
INLINE_ALWAYS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "title", "th", "td", "summary", "script", "style"}


def pretty(src):
    """Indent the markup one tag per line; elements that hold text stay on one line."""
    toks = [t for t in re.split(r"(<!--.*?-->|<[^>]+>)", src, flags=re.S) if t and t.strip() != ""]
    root = {"tag": None, "kids": []}
    stack = [root]
    for t in toks:
        if t.startswith("<!") or not t.startswith("<"):
            stack[-1]["kids"].append(t.strip() if t.startswith("<!") else t)
            continue
        m = re.match(r"</?\s*([a-zA-Z0-9]+)", t)
        name = m.group(1).lower()
        if t.startswith("</"):
            if len(stack) > 1:
                stack.pop()
            continue
        node = {"tag": name, "open": t, "kids": []}
        stack[-1]["kids"].append(node)
        if not (name in VOID or t.endswith("/>")):
            stack.append(node)

    def flat(n):
        if isinstance(n, str):
            return n
        if n["tag"] in VOID or n["open"].endswith("/>"):
            return n["open"]
        return n["open"] + "".join(flat(k) for k in n["kids"]) + f"</{n['tag']}>"

    out = []

    def walk(n, depth):
        pad = "  " * depth
        for k in n["kids"]:
            if isinstance(k, str):
                out.append(pad + k.strip())
            elif (k["tag"] in INLINE_ALWAYS or any(isinstance(c, str) and not c.startswith("<!") for c in k["kids"])
                  or (k["tag"] == "svg" and 'width="0"' in k["open"])):
                out.append(pad + flat(k))
            elif k["tag"] in VOID or k["open"].endswith("/>") or not k["kids"]:
                out.append(pad + flat(k))
            else:
                out.append(pad + k["open"])
                walk(k, depth + 1)
                out.append(pad + f"</{k['tag']}>")

    walk(root, 0)
    return "<!doctype html>" + chr(10) + chr(10).join(out) + chr(10)

def main():
    svg = sprite()
    files = {int(os.path.basename(f).split("-")[0]): f for f in glob.glob(os.path.join(DATA, "*.docx"))}
    for n, f in sorted(files.items()):
        d = parse(f)
        name = f"masters-{SLUGS[n]}.html"
        with open(os.path.join(ROOT, name), "w", encoding="utf8", newline="\n") as fh:
            fh.write(pretty(re.sub(r"^<!doctype html>\s*", "", page(n, d, svg))))
        print(n, name, d["th"], "| plans:", len(d["blocks"]), "| committee:", len(d["committee"]),
              "| docs:", len(d["docs_general"]), len(d["docs_faculty"]), "| quals:", [len(q[1]) for q in d["quals"]])


if __name__ == "__main__":
    main()
