"""Construit un Reel « extrait de prédication » (habillage rouge + outro + compression + planche).

Usage :
  py -3.14 studio/extrait.py JC-036 sources_externes/x/source.mp4 120.0-185.5 [200.0-230.0 ...]

Chaque segment est pré-découpé avec réencodage (jamais -c copy, piège n°7), concaténé par filtre
(piège JC-013), habillé avec des images fixes en -loop 1 (piège n°2) et une borne -t explicite à
chaque étape (piège JC-018). Le recadrage dépend de la résolution de la source.
"""
import glob
import os
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HAB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ressources")
OUTRO = os.path.join(HAB, "JC-029_outro.mp4")
OUTRO_DUREE = 3.552
CROPS_PAR_LARGEUR = {720: "crop=653:712:67:0", 864: "crop=784:854:80:0", 1024: "crop=929:1013:95:0", 1080: "crop=980:1068:100:0"}


class _Crops(dict):
    # Les sources 4:5 varient parfois de quelques pixels en hauteur (720x902) : on choisit par largeur.
    def __getitem__(self, taille):
        w, h = taille[0], taille[1]
        if w in CROPS_PAR_LARGEUR and w < h:
            return CROPS_PAR_LARGEUR[w]
        # Autre format (ex. YouTube 16:9) : recadrage centré au rapport de la fenêtre vidéo (890x970).
        # On garde le haut de l'image (82 %) : les chaînes YouTube incrustent souvent un bandeau-titre en bas.
        r = 890 / 970
        if w / h > r:
            hu = int(h * 0.82) // 2 * 2
            cw = int(hu * r) // 2 * 2
            return f"crop={cw}:{hu}:{(w - cw) // 2}:0"
        ch = int(w / r) // 2 * 2
        return f"crop={w}:{ch}:0:0"


CROPS = _Crops()


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def resolution(src):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=width,height",
                          "-of", "csv=p=0", src], capture_output=True, text=True, check=True).stdout
    w, h = out.strip().splitlines()[0].split(",")
    return int(w), int(h)


def planche(video, out):
    tmp = tempfile.mkdtemp()
    ff("-i", video, "-vf", "fps=2,scale=160:-1", os.path.join(tmp, "f%04d.jpg"))
    files = sorted(glob.glob(os.path.join(tmp, "f*.jpg")))
    w, h = Image.open(files[0]).size
    cols = 15
    rows = (len(files) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * w, rows * (h + 14)), "white")
    d = ImageDraw.Draw(sheet)
    for i, f in enumerate(files):
        x, y = (i % cols) * w, (i // cols) * (h + 14)
        sheet.paste(Image.open(f), (x, y + 14))
        d.text((x + 2, y), f"{i / 2:.1f}s", fill="black")
    sheet.save(out, quality=80)


def main():
    ident, src, segs = sys.argv[1], sys.argv[2], sys.argv[3:]
    sortie = os.path.join(RACINE, "sorties", ident)
    tmp = os.path.join(sortie, "tmp")
    os.makedirs(tmp, exist_ok=True)
    crop = CROPS[resolution(src)]

    morceaux, total = [], 0.0
    for i, s in enumerate(segs):
        a, b = (float(x) for x in s.split("-"))
        p = os.path.join(tmp, f"seg{i}.mp4")
        ff("-ss", str(a), "-i", src, "-t", f"{b - a:.3f}", "-vf", "fps=30", "-c:v", "libx264", "-preset", "fast",
           "-crf", "18", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", p)
        morceaux.append(p)
        total += b - a
    brut = os.path.join(tmp, "seg_raw.mp4")
    if len(morceaux) == 1:
        brut = morceaux[0]
    else:
        entrees = sum((["-i", m] for m in morceaux), [])
        chaine = "".join(f"[{i}:v][{i}:a]" for i in range(len(morceaux)))
        ff(*entrees, "-filter_complex", f"{chaine}concat=n={len(morceaux)}:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]",
           "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-c:a", "aac", "-b:a", "128k", brut)

    main_mp4 = os.path.join(sortie, f"{ident}_main.mp4")
    ff("-i", brut, "-loop", "1", "-i", os.path.join(HAB, "bg_rouge.png"), "-loop", "1", "-i", os.path.join(HAB, "overlay_rouge.png"),
       "-loop", "1", "-i", os.path.join(HAB, "mask_rouge.png"), "-filter_complex",
       f"[0:v]{crop},scale=890:970,setsar=1,fps=30[c];[c][3:v]alphamerge[m];[1:v]scale=1080:1920,setsar=1[bg];"
       "[bg][m]overlay=95:310:shortest=1[s1];[2:v]scale=1080:1920,setsar=1[ov];[s1][ov]overlay=0:0:shortest=1,format=yuv420p[v]",
       "-map", "[v]", "-map", "0:a", "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "fast", "-crf", "18",
       "-c:a", "aac", "-b:a", "128k", main_mp4)

    final = os.path.join(sortie, f"{ident}.mp4")
    duree = total + OUTRO_DUREE
    ff("-i", main_mp4, "-i", OUTRO, "-filter_complex",
       "[0:v]fps=30,setsar=1[v0];[1:v]fps=30,setsar=1[v1];[0:a]aresample=48000,aformat=channel_layouts=stereo[a0];"
       "[1:a]aresample=48000,aformat=channel_layouts=stereo[a1];[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]",
       "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-c:a", "aac", "-b:a", "128k",
       "-t", f"{duree:.3f}", "-movflags", "+faststart", final)
    comp = os.path.join(sortie, f"{ident}_compresse.mp4")
    ff("-i", final, "-c:v", "libx264", "-preset", "medium", "-b:v", "520k", "-maxrate", "700k", "-bufsize", "1400k",
       "-c:a", "aac", "-b:a", "96k", "-t", f"{duree:.3f}", "-movflags", "+faststart", comp)
    planche(comp, os.path.join(sortie, "planche.jpg"))
    print(f"OK {ident} : {duree:.1f} s, {os.path.getsize(comp) / 1e6:.1f} Mo")


if __name__ == "__main__":
    main()
