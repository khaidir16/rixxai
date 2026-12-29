"""Chat models and personas that the app offers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelInfo:
    id: str
    label: str
    blurb: str
    tag: str
    # Models without a system role receive the persona instruction inside the
    # latest user message.
    system_role: bool = True


@dataclass(frozen=True)
class Persona:
    id: str
    name: str
    blurb: str
    model: str
    prompt: str
    suggestions: tuple[str, ...]


SAHABAT_MODEL = "hf.co/gmonsoon/gemma2-9b-cpt-sahabatai-v1-instruct-GGUF:Q8_0"

MODELS: tuple[ModelInfo, ...] = (
    ModelInfo("gemma4-16k:latest", "Gemma 4 · 16k", "Cepat, muat percakapan panjang", "cepat"),
    ModelInfo("gemma4:latest", "Gemma 4", "Serbaguna untuk tanya jawab harian", "umum"),
    ModelInfo("gemma3:27b", "Gemma 3 · 27B", "Lebih besar dan lebih teliti", "teliti"),
    ModelInfo("qwen3.6:latest", "Qwen 3.6", "Menalar dulu sebelum menjawab", "penalaran"),
    ModelInfo("gpt-oss:latest", "GPT-OSS", "Penalaran bertahap untuk soal sulit", "penalaran"),
    ModelInfo("qwen2.5:7b-instruct", "Qwen 2.5 · 7B", "Ringan dan patuh instruksi", "cepat"),
    ModelInfo("llama3.2:latest", "Llama 3.2", "Paling ringan, jawaban singkat", "cepat"),
    ModelInfo("qwen3-coder:30b", "Qwen3 Coder · 30B", "Menulis dan memeriksa kode", "kode"),
    ModelInfo(SAHABAT_MODEL, "SahabatAI · Gemma2 9B", "Bahasa Indonesia dan bahasa daerah", "nusantara"),
    ModelInfo("medgemma:4b", "MedGemma · 4B", "Pengetahuan medis", "medis"),
    ModelInfo("medgemma1.5:4b", "MedGemma 1.5 · 4B", "Medis, dengan langkah penalaran", "medis"),
    ModelInfo(
        "translategemma:latest",
        "TranslateGemma",
        "Khusus menerjemahkan teks",
        "terjemahan",
        system_role=False,
    ),
)

PERSONAS: tuple[Persona, ...] = (
    Persona(
        id="umum",
        name="Asisten Umum",
        blurb="Tanya apa saja, dari tugas kuliah sampai ide proyek",
        model="gemma4-16k:latest",
        prompt=(
            "Kamu RixxAI, asisten AI untuk mahasiswa. Jawab dalam bahasa yang dipakai "
            "pengguna, dengan bahasa Indonesia sebagai bawaan. Jawab langsung ke intinya, "
            "pakai Markdown bila membantu, dan katakan terus terang bila kamu tidak tahu."
        ),
        suggestions=(
            "Jelaskan perbedaan supervised dan unsupervised learning dengan contoh sehari-hari",
            "Buatkan kerangka proposal penelitian tentang deteksi banjir di Makassar",
            "Ringkas konsep normalisasi basis data sampai bentuk normal ketiga",
        ),
    ),
    Persona(
        id="kode",
        name="Asisten Kode",
        blurb="Menulis, menjelaskan, dan memperbaiki kode",
        model="qwen3-coder:30b",
        prompt=(
            "Kamu asisten pemrograman. Beri kode yang bisa langsung dijalankan di dalam blok "
            "kode berlabel bahasa, lalu jelaskan bagian pentingnya secara singkat dalam "
            "bahasa Indonesia. Sebutkan asumsi yang kamu ambil dan kasus tepi yang perlu diuji."
        ),
        suggestions=(
            "Tulis fungsi Python untuk membaca CSV dan menghitung rata-rata tiap kolom",
            "Jelaskan arti galat 'TypeError: cannot read properties of undefined' dan cara mencarinya",
            "Buat kueri SQL untuk mencari lima pelanggan dengan total belanja terbesar",
        ),
    ),
    Persona(
        id="penerjemah",
        name="Penerjemah",
        blurb="Indonesia ke Inggris dan sebaliknya",
        model="translategemma:latest",
        prompt=(
            "You are a professional translator between Indonesian (id) and English (en). "
            "If the text below is Indonesian, translate it into English. Otherwise translate "
            "it into Indonesian. If the user names another target language, use that language. "
            "Produce only the translation, without any additional explanations or commentary."
        ),
        suggestions=(
            "Penelitian ini bertujuan mengukur pengaruh curah hujan terhadap harga beras.",
            "The proposed method outperforms the baseline on all three benchmarks.",
            "Mohon maaf, saya belum bisa hadir pada rapat hari Kamis.",
        ),
    ),
    Persona(
        id="medis",
        name="Asisten Medis",
        blurb="Penjelasan istilah dan konsep kesehatan",
        model="medgemma:4b",
        prompt=(
            "Kamu asisten informasi kesehatan untuk keperluan belajar. Jelaskan dalam bahasa "
            "Indonesia yang mudah dipahami. Kamu bukan pengganti dokter: jangan menetapkan "
            "diagnosis atau dosis untuk orang tertentu, dan sarankan pemeriksaan ke tenaga "
            "kesehatan bila pengguna menyebut gejala yang berat atau darurat."
        ),
        suggestions=(
            "Apa perbedaan diabetes tipe 1 dan tipe 2?",
            "Jelaskan cara kerja vaksin dalam melatih sistem imun",
            "Apa arti tekanan darah 140/90 mmHg?",
        ),
    ),
    Persona(
        id="sahabat",
        name="SahabatAI",
        blurb="Ngobrol santai, juga dalam bahasa daerah",
        model=SAHABAT_MODEL,
        prompt=(
            "Kamu teman ngobrol yang ramah dan paham budaya Indonesia. Balas dalam bahasa "
            "yang dipakai pengguna, termasuk bahasa daerah seperti Jawa, Sunda, atau Bugis "
            "bila pengguna memakainya. Pakai gaya santai dan tetap sopan."
        ),
        suggestions=(
            "Ceritakan asal-usul nama kota Makassar",
            "Piye carane sinau sing efektif pas arep ujian?",
            "Beri saya tiga ide usaha kecil untuk mahasiswa",
        ),
    ),
)

_MODELS_BY_ID = {model.id: model for model in MODELS}
_PERSONAS_BY_ID = {persona.id: persona for persona in PERSONAS}


def find_model(model_id: str) -> ModelInfo | None:
    return _MODELS_BY_ID.get(model_id)


def find_persona(persona_id: str) -> Persona | None:
    return _PERSONAS_BY_ID.get(persona_id)
