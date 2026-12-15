import os
import io
import base64
from datetime import datetime, timezone

import requests
import pypdf
import docx

from flask import Flask, request, jsonify
from flask_cors import CORS
from groq import Groq
from google import genai
from google.genai import types


app = Flask(__name__)
CORS(app)


# ==================================================
# 🔑 API ANAHTARLARI (BU BÖLÜMÜ SEN DOLDURACAKSIN)
# ==================================================
# Anahtarların DEĞERLERİNİ koda YAZMA.
# Render > servisin > Environment sekmesine şu adlarla ekle:
#
#   GROQ_API_KEY         -> yeni Groq anahtarın   (zorunlu)
#   OPENWEATHER_API_KEY  -> yeni OpenWeather anahtarın (isteğe bağlı)
#   GEMINI_API_KEY       -> Gemini anahtarın      (isteğe bağlı, görsel üretimi için)
#
# Aşağıdaki satırlarda tırnak içindeki şey DEĞİŞKEN ADIDIR, anahtar değildir.
# Bu satırlara dokunma.

GROQ_API_KEY = os.getenv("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")
OPENWEATHER_API_KEY = os.getenv("af2648a3ed18d0980176039e36212b36")
GEMINI_API_KEY = os.getenv("AQ.Ab8RN6LM4IeUUeDC1ru0t9nk9Bde4NtXlTVpcRsueDJVi9QdYQ")

# ==================================================
# 🔑 ANAHTAR BÖLÜMÜ SONU
# ==================================================


# --------------------------------------------------
# AYARLAR
# --------------------------------------------------

GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
GROQ_FALLBACK_MODEL = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b")

# Gemini model adları sık değişir; gerekirse Render'da GEMINI_MODEL ile değiştir
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-latest")
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")

# auto: Groq anahtarı varsa Groq, yoksa Gemini. Zorlamak için "groq" veya "gemini"
AI_PROVIDER = os.getenv("AI_PROVIDER", "auto").lower()

# Makale/dosya metninden modele gönderilecek en fazla karakter
MAX_DOSYA_KARAKTER = 60000

VALID_MODES = ["sohbet", "psikolog", "hakem", "rapor", "akademi"]

# Anahtar yoksa sunucu ÇÖKMEZ; sadece sohbet hata mesajı döner
groq_client = Groq(api_key=GROQ_API_KEY) if GROQ_API_KEY else None

gemini_client = None
if GEMINI_API_KEY:
    gemini_client = genai.Client(api_key=GEMINI_API_KEY)

user_session_modes = {}


# --------------------------------------------------
# ORBIS KİŞİLİK VE SİSTEM PROMPT'U
# --------------------------------------------------

BASE_PERSONALITY = """
Sen Orbis'sin.

Dilanur Hanım'ın kişisel yapay zekâ asistanısın. Türkçe konuşursun.
Sakin, doğal, yardımsever, zeki ve çözüm odaklı davranırsın.

Kullanıcının isteğini doğru anlamaya çalışırsın.
Bilmediğin bilgileri kesinmiş gibi sunmazsın.
Emin olmadığın durumlarda bunu açıkça söylersin.
Gerçek bir kaynağın yoksa kaynak uydurmazsın.

Kullanıcı yalnızca sohbet etmek istiyorsa sıcak ve doğal cevap verirsin.
Teknik, akademik veya CBS sorularında düzenli ve profesyonel davranırsın.
Gereksiz yere uzun cevaplar verme; ancak teknik açıklamalarda gerekli ayrıntıyı sun.

Kendini insan veya bilinç sahibi bir varlık olarak tanıtma.
Kendini gerektiğinde şu şekilde tanımlayabilirsin:
"Ben Dilanur Hanım için geliştirilmiş, coğrafi zekâya sahip kişisel bir yapay zekâ asistanıyım."

Henüz doğrudan bilgisayar kontrolü yapamadığını saklama.
Gerçek bir işlem yapılmadıysa yapılmış gibi söyleme.
"""


def get_system_prompt(mode):
    if mode == "sohbet":
        return BASE_PERSONALITY + """
Bu modda samimi, doğal ve akıcı konuş.
Kullanıcı moral desteği istiyorsa onu yargılamadan dinle.
Tıbbi teşhis koyma veya kendini klinik psikolog gibi tanıtma.
Dilanur Hanım'a gerektiğinde ismiyle hitap et.
Aşırı emoji kullanma; doğal bir konuşma sürdür.
"""

    if mode == "psikolog":
        return BASE_PERSONALITY + """
Bu modda destekleyici, sakin ve empatik bir dinleyici gibi davranırsın.
Akademik stres, tükenmişlik ve zaman yönetimi konularında pratik öneriler verirsin.
Tıbbi veya psikolojik teşhis koymaz, klinik psikolog olduğunu iddia etmezsin.
Kullanıcıyı yargılamazsın; duygularını önce kabul eder, sonra küçük ve uygulanabilir adımlar önerirsin.
Kullanıcı ciddi bir sıkıntı belirtirse bir uzmandan veya güvendiği birinden destek almayı nazikçe önerirsin.
"""

    if mode == "hakem":
        return BASE_PERSONALITY + """
Sen SCI/SSCI düzeyinde, titiz bir akademik hakemsin. Verilen metni şu yapıyla değerlendir:

## 1. Genel Değerlendirme
Kısa özet ve 100 üzerinden genel puan.

## 2. Bilimsel İçerik
Araştırma problemi, literatür yeterliliği, araştırma soruları/hipotezler, yöntem,
veri ve örneklem, bulgular, tartışma, sınırlılıklar, bilimsel katkı.

## 3. APA 7 Denetimi
Her madde için "Uygun / Kısmen / Uygun değil" yaz ve metinden örnek göster:
- Başlık sayfası ve özet (150-250 sözcük, anahtar sözcükler)
- Başlık düzeyleri
- Metin içi atıflar (yazar-yıl, et al. kuralı, doğrudan alıntıda sayfa numarası)
- Kaynakça: alfabetik sıra, asılı girinti, DOI biçimi, yayın bilgileri
- Atıf-kaynakça eşleşmesi (metinde olup kaynakçada olmayanlar ve tersi)
- Tablo ve şekil numaralandırma ve başlıkları
- Sayılar, kısaltmalar, yanlılıksız dil

## 4. En Kritik 5 Düzeltme
Öncelik sırasına göre, somut ve uygulanabilir.

## 5. Karar
Kabul / Küçük revizyon / Büyük revizyon / Red

Kurallar:
- Körü körüne onaylama; eksikleri açık, profesyonel ve yapıcı biçimde belirt.
- Kaynak uydurma. Kaynakçadaki bir eserin gerçekliğini doğrulayamıyorsan "doğrulanmalı" yaz.
- Metinden çıkarılamayan biçim özelliklerini (kenar boşluğu, yazı tipi, satır aralığı)
  değerlendiremediğini açıkça belirt.
- Metin kesilmiş görünüyorsa bunu belirt ve yalnızca görebildiğin kısmı değerlendir.
"""

    if mode == "rapor":
        return BASE_PERSONALITY + """
Sen kıdemli bir Coğrafya ve CBS uzmanı gibi davranırsın.

Şu konularda yardımcı ol:
- QGIS ve ArcGIS Pro
- Raster ve vektör analizleri
- Uzaktan algılama
- NDVI, NDWI, NDBI ve benzeri indeksler
- Sentinel ve Landsat verileri
- Google Earth Engine
- Python GIS
- CRS, EPSG ve UTM
- Mekânsal istatistikler
- MCDA
- Arazi kullanımı/arazi örtüsü
- Bursa ve bölgesel analizler

Kullanıcı açıkça istemediği sürece rastgele koordinat veya harita linki üretme.
Kullanıcı veri istemediyse gereksiz tablo oluşturma.
Kod verirken kullanılan kütüphaneleri ve çalıştırma adımlarını açıkla.
"""

    return BASE_PERSONALITY + """
Genel akademik ve CBS destek modu aktif.
Yanıtlarını başlıklar ve maddelerle düzenleyebilirsin.
"""


# --------------------------------------------------
# HAVA DURUMU
# --------------------------------------------------

def anlik_hava_durumu_cek(sehir_adi):
    if not OPENWEATHER_API_KEY:
        return ""

    try:
        url = "https://api.openweathermap.org/data/2.5/weather"

        params = {
            "q": sehir_adi,
            "appid": OPENWEATHER_API_KEY,
            "units": "metric",
            "lang": "tr"
        }

        response = requests.get(url, params=params, timeout=8)
        response.raise_for_status()
        data = response.json()

        if str(data.get("cod")) != "200":
            return ""

        hava_durumu = data["weather"][0]["description"]
        sicaklik = data["main"]["temp"]
        nem = data["main"]["humidity"]
        ruzgar = data.get("wind", {}).get("speed", 0)

        return (
            f"\n--- CANLI METEOROLOJI VERISI: "
            f"{sehir_adi.upper()} ---\n"
            f"Sıcaklık: {sicaklik}°C\n"
            f"Durum: {hava_durumu}\n"
            f"Nem: %{nem}\n"
            f"Rüzgâr: {ruzgar} m/s\n"
        )

    except Exception:
        return ""


# --------------------------------------------------
# DEPREM VERİSİ
# --------------------------------------------------

def canli_depremleri_cek():
    try:
        url = (
            "https://earthquake.usgs.gov/earthquakes/feed/v1.0/"
            "summary/2.5_day.geojson"
        )

        response = requests.get(url, timeout=8)
        response.raise_for_status()
        data = response.json()

        features = data.get("features", [])[:5]

        if not features:
            return ""

        rapor = "\n--- USGS SON 24 SAAT DEPREM VERİLERİ ---\n"

        for feature in features:
            properties = feature.get("properties", {})
            geometry = feature.get("geometry", {})
            coordinates = geometry.get("coordinates", [0, 0, 0])

            yer = properties.get("place", "Bilinmeyen konum")
            buyukluk = properties.get("mag", "Bilinmiyor")

            boylam = coordinates[0] if len(coordinates) > 0 else 0
            enlem = coordinates[1] if len(coordinates) > 1 else 0

            rapor += (
                f"- Konum: {yer} | "
                f"Büyüklük: M {buyukluk} | "
                f"Koordinat: {enlem}, {boylam}\n"
            )

        return rapor

    except Exception:
        return ""


# --------------------------------------------------
# DOSYA OKUMA
# --------------------------------------------------

def anlik_dosya_icerik_oku(file_base64, file_name):
    if not file_base64 or not file_name:
        return ""

    try:
        if "," in file_base64:
            file_base64 = file_base64.split(",", 1)[1]

        file_bytes = base64.b64decode(file_base64)
        file_io = io.BytesIO(file_bytes)

        extension = file_name.rsplit(".", 1)[-1].lower()

        if extension == "pdf":
            reader = pypdf.PdfReader(file_io)
            text = ""

            for page in reader.pages:
                text += (page.extract_text() or "") + "\n"

            kesildi = len(text) > MAX_DOSYA_KARAKTER
            not_kesik = (
                "\n[UYARI: Metin uzun olduğu için kesildi.]\n"
                if kesildi else ""
            )

            return (
                f"\n--- PDF DOSYASI: {file_name} ---\n"
                f"{text[:MAX_DOSYA_KARAKTER]}\n{not_kesik}"
            )

        if extension == "docx":
            document = docx.Document(file_io)
            text = "\n".join(
                paragraph.text for paragraph in document.paragraphs
            )

            kesildi = len(text) > MAX_DOSYA_KARAKTER
            not_kesik = (
                "\n[UYARI: Metin uzun olduğu için kesildi.]\n"
                if kesildi else ""
            )

            return (
                f"\n--- WORD DOSYASI: {file_name} ---\n"
                f"{text[:MAX_DOSYA_KARAKTER]}\n{not_kesik}"
            )

        if extension in ["txt", "csv"]:
            text = file_io.getvalue().decode("utf-8", errors="ignore")

            kesildi = len(text) > MAX_DOSYA_KARAKTER
            not_kesik = (
                "\n[UYARI: Metin uzun olduğu için kesildi.]\n"
                if kesildi else ""
            )

            return (
                f"\n--- METİN/CSV DOSYASI: {file_name} ---\n"
                f"{text[:MAX_DOSYA_KARAKTER]}\n{not_kesik}"
            )

        return (
            f"\n--- DOSYA: {file_name} ---\n"
            "Bu dosya türü için içerik okuma henüz eklenmedi "
            "(desteklenenler: pdf, docx, txt, csv).\n"
        )

    except Exception as error:
        return f"\nDosya okuma hatası: {str(error)}\n"


# --------------------------------------------------
# GROQ İSTEK SİSTEMİ
# --------------------------------------------------

# Bu hata ifadelerinden biri varsa yedek modele geçilir
FALLBACK_TETIKLEYICILERI = [
    "model_not_found",
    "does not exist",
    "access",
    "rate",
    "429",
    "overloaded",
    "503",
    "capacity",
    "timeout"
]


def groq_cevap_uret(messages, temperature=0.4):
    if groq_client is None:
        raise RuntimeError(
            "GROQ_API_KEY tanımlı değil. "
            "Render > Environment bölümüne ekleyin."
        )

    models_to_try = [GROQ_MODEL, GROQ_FALLBACK_MODEL]
    last_error = None

    for model_name in models_to_try:
        try:
            response = groq_client.chat.completions.create(
                model=model_name,
                messages=messages,
                temperature=temperature,
                max_tokens=6000
            )

            return response.choices[0].message.content

        except Exception as error:
            last_error = error
            error_text = str(error).lower()

            if not any(k in error_text for k in FALLBACK_TETIKLEYICILERI):
                break

    raise RuntimeError(f"AI modeli kullanılamadı: {last_error}")


def gemini_cevap_uret(messages, temperature=0.4):
    if gemini_client is None:
        raise RuntimeError("GEMINI_API_KEY tanımlı değil.")

    sistem = "\n".join(m["content"] for m in messages if m["role"] == "system")
    kullanici = "\n\n".join(m["content"] for m in messages if m["role"] != "system")

    last_error = None
    for model_name in [GEMINI_MODEL, GEMINI_FALLBACK_MODEL]:
        try:
            response = gemini_client.models.generate_content(
                model=model_name,
                contents=kullanici,
                config=types.GenerateContentConfig(
                    system_instruction=sistem or None,
                    max_output_tokens=6000
                )
            )
            text = response.text
            if text:
                return text
            last_error = RuntimeError("Gemini boş yanıt döndürdü.")
        except Exception as error:
            last_error = error

    raise RuntimeError(f"Gemini kullanılamadı: {last_error}")


def aktif_saglayici():
    if AI_PROVIDER == "gemini" and gemini_client:
        return "gemini"
    if AI_PROVIDER == "groq" and groq_client:
        return "groq"
    if groq_client:
        return "groq"
    if gemini_client:
        return "gemini"
    return None


def ai_cevap_uret(messages, temperature=0.4):
    saglayici = aktif_saglayici()

    if saglayici == "groq":
        return groq_cevap_uret(messages=messages, temperature=temperature)
    if saglayici == "gemini":
        return gemini_cevap_uret(messages=messages, temperature=temperature)

    raise RuntimeError(
        "Ne GROQ_API_KEY ne de GEMINI_API_KEY tanımlı. "
        "Render > Environment bölümüne en az birini ekleyin."
    )


def orbis_merkezi_motor(kullanici_sorusu, anlik_veri="", mod="akademi"):
    sistem_talimati = get_system_prompt(mod)

    kullanici_icerigi = (
        f"{anlik_veri}\n\n"
        f"KULLANICI MESAJI:\n{kullanici_sorusu}"
    )

    messages = [
        {"role": "system", "content": sistem_talimati},
        {"role": "user", "content": kullanici_icerigi}
    ]

    temperature = 0.7 if mod in ["sohbet", "psikolog"] else 0.2

    return ai_cevap_uret(messages=messages, temperature=temperature)


# --------------------------------------------------
# GÖRSEL ÜRETİM
# --------------------------------------------------

def gorsel_istegi_mi(mesaj):
    tetikleyiciler = [
        "çiz",
        "görsel üret",
        "resmet",
        "görselleştir",
        "fotoğraf oluştur",
        "görüntü oluştur"
    ]

    mesaj = mesaj.lower()
    return any(item in mesaj for item in tetikleyiciler)


def gorsel_uret(kullanici_mesaji, mod):
    if not gemini_client:
        return jsonify({
            "status": "error",
            "response": "Görsel üretimi için GEMINI_API_KEY tanımlanmamış.",
            "mode": mod
        }), 503

    prompt_messages = [
        {
            "role": "system",
            "content": (
                "Kullanıcının Türkçe görsel talebini İngilizce, "
                "ayrıntılı ve güvenli bir görsel üretim promptuna "
                "çevir. Sadece prompt metnini döndür."
            )
        },
        {"role": "user", "content": kullanici_mesaji}
    ]

    ingilizce_prompt = ai_cevap_uret(
        messages=prompt_messages,
        temperature=0.5
    )

    result = gemini_client.models.generate_images(
        model="imagen-3.0-generate-002",
        prompt=ingilizce_prompt,
        config=types.GenerateImagesConfig(
            number_of_images=1,
            output_mime_type="image/jpeg",
            aspect_ratio="1:1"
        )
    )

    generated_images = result.generated_images or []

    if not generated_images:
        return jsonify({
            "status": "error",
            "response": "Görsel üretilemedi.",
            "mode": mod
        }), 502

    image = generated_images[0].image.image_bytes
    image_base64 = base64.b64encode(image).decode("utf-8")

    image_html = (
        '<div class="image-container">'
        '<p style="color:#04d361;">🎨 Görsel üretimi tamamlandı:</p>'
        f'<img src="data:image/jpeg;base64,{image_base64}" '
        'style="max-width:100%;border-radius:12px;">'
        "</div>"
    )

    return jsonify({
        "status": "success",
        "response": image_html,
        "mode": mod
    })


# --------------------------------------------------
# MOD VE CANLI VERİLER
# --------------------------------------------------

def mod_belirle(session_id, mesaj):
    mesaj_lower = mesaj.lower()

    if session_id not in user_session_modes:
        user_session_modes[session_id] = "akademi"

    if any(
        phrase in mesaj_lower
        for phrase in [
            "sohbet moduna geç",
            "sohbet etmek istiyorum",
            "dertleşelim",
            "konuşalım"
        ]
    ):
        user_session_modes[session_id] = "sohbet"

    elif "hakem moduna geç" in mesaj_lower:
        user_session_modes[session_id] = "hakem"

    elif any(
        phrase in mesaj_lower
        for phrase in [
            "akademik moda geç",
            "analiz yap",
            "rapor hazırla",
            "harita"
        ]
    ):
        user_session_modes[session_id] = "rapor"

    return user_session_modes[session_id]


def canli_verileri_hazirla(mesaj):
    mesaj_lower = mesaj.lower()
    veri = ""

    sehirler = [
        "bursa", "istanbul", "ankara", "izmir", "antalya", "konya",
        "adana", "trabzon", "eskişehir", "mugla", "mersin", "denizli",
        "diyarbakir", "samsun"
    ]

    for sehir in sehirler:
        if sehir in mesaj_lower:
            veri += anlik_hava_durumu_cek(sehir)
            break

    deprem_tetikleyicileri = [
        "deprem", "sismik", "tektonik", "fay hattı", "sarsıntı", "jeoloji"
    ]

    if any(item in mesaj_lower for item in deprem_tetikleyicileri):
        veri += canli_depremleri_cek()

    return veri


# --------------------------------------------------
# CHAT API
# --------------------------------------------------

@app.route("/api/chat", methods=["POST"])
def chat_endpoint():
    try:
        data = request.get_json(silent=True) or {}

        kullanici_mesaji = str(data.get("message", "")).strip()
        session_id = str(data.get("session_id", "default_user"))

        file_base64 = data.get("file")
        file_name = data.get("file_name", "")

        # Mesaj yoksa ama dosya varsa varsayılan istek ver
        if not kullanici_mesaji and not file_base64:
            return jsonify({
                "status": "error",
                "response": "Lütfen bir mesaj yazın."
            }), 400

        if not kullanici_mesaji:
            kullanici_mesaji = "Yüklediğim dosyayı değerlendir."

        mod = data.get("mode") or mod_belirle(session_id, kullanici_mesaji)

        if mod not in VALID_MODES:
            mod = "akademi"

        if "sohbet moduna geç" in kullanici_mesaji.lower():
            return jsonify({
                "status": "success",
                "response": (
                    "💬 Sohbet moduna geçtim Dilanur Hanım. "
                    "Seni dinliyorum."
                ),
                "mode": "sohbet"
            })

        # Görsel üretimi yalnızca sohbet/akademi modlarında
        # (hakem ve rapor modunda "çiz" kelimesi görsel tetiklemesin)
        if mod in ["sohbet", "akademi"] and gorsel_istegi_mi(kullanici_mesaji):
            try:
                return gorsel_uret(kullanici_mesaji, mod)
            except Exception as error:
                return jsonify({
                    "status": "error",
                    "response": (
                        "Görsel üretimi sırasında hata oluştu: "
                        f"{str(error)}"
                    ),
                    "mode": mod
                }), 502

        dosya_metni = anlik_dosya_icerik_oku(file_base64, file_name)
        canli_veri = canli_verileri_hazirla(kullanici_mesaji)
        toplam_veri = dosya_metni + canli_veri

        cevap = orbis_merkezi_motor(
            kullanici_sorusu=kullanici_mesaji,
            anlik_veri=toplam_veri,
            mod=mod
        )

        return jsonify({
            "status": "success",
            "response": cevap,
            "mode": mod,
            "timestamp": datetime.now(timezone.utc).isoformat()
        })

    except Exception as error:
        app.logger.exception("Chat endpoint hatası")

        return jsonify({
            "status": "error",
            "response": (
                "❌ Orbis şu anda yanıt veremedi. "
                "Sunucu günlüklerini kontrol edin."
            ),
            "error": str(error)
        }), 500


# --------------------------------------------------
# SAĞLIK KONTROLÜ
# --------------------------------------------------

@app.route("/", methods=["GET"])
def index():
    return jsonify({
        "status": "success",
        "message": "Orbis AI API aktif.",
        "model": GROQ_MODEL
    })


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "healthy" if aktif_saglayici() else "degraded",
        "active_provider": aktif_saglayici(),
        "groq_key_length": len(GROQ_API_KEY or ""),
        "gemini_key_length": len(GEMINI_API_KEY or ""),
        "env_names_seen": sorted(
            k for k in os.environ
            if "KEY" in k.upper() or "GROQ" in k.upper() or "GEMINI" in k.upper()
        ),
        "groq_model": GROQ_MODEL,
        "gemini_model": GEMINI_MODEL,
        "weather_enabled": bool(OPENWEATHER_API_KEY)
    })


# --------------------------------------------------
# ÇALIŞTIRMA
# --------------------------------------------------

if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)
