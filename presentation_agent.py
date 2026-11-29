import os
os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"

import json
import re
import io
import requests
import torch
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from diffusers import StableDiffusionPipeline, AutoencoderKL
from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from ddgs import DDGS
from scipy.interpolate import make_interp_spline

# ============================================================
# 1. НАСТРОЙКА МОДЕЛИ (LLM)
# ============================================================

llm = ChatOllama(
    model="rusmind",
    base_url="http://127.0.0.1:11434",
    temperature=0.3,
    num_predict=8192
)

# ============================================================
# 2. ГЕНЕРАТОР КАРТИНОК (Stable Diffusion)
# ============================================================

USE_CUDA = torch.cuda.is_available()
pipe = None

USE_CUDA = torch.cuda.is_available()
_pipe = None

def get_pipe():
    """Ленивая загрузка модели Stable Diffusion (только при первом использовании)."""
    global _pipe
    if _pipe is not None:
        return _pipe
    
    if not USE_CUDA:
        return None
        
    print("🎨 CUDA доступна. Загрузка VAE и модели Stable Diffusion...")
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    VAE_PATH = os.path.join(BASE_DIR, "vae", "vae-ft-mse-840000-ema-pruned.safetensors")
    
    vae = AutoencoderKL.from_single_file(VAE_PATH, torch_dtype=torch.float16)
    _pipe = StableDiffusionPipeline.from_pretrained(
        "SG161222/Realistic_Vision_V5.1_noVAE",
        vae=vae,
        torch_dtype=torch.float16,
        safety_checker=None
    )
    _pipe.enable_model_cpu_offload()
    _pipe.enable_attention_slicing()
    return _pipe

NEGATIVE_PROMPT = (
    "(deformed iris, deformed pupils, semi-realistic, cgi, 3d, render, sketch, "
    "cartoon, drawing, anime:1.4), text, close up, cropped, out of frame, "
    "worst quality, low quality, jpeg artifacts, ugly, duplicate, morbid, "
    "mutilated, (extra fingers:1.5), (mutated hands:1.5), (poorly drawn hands:1.5), "
    "(poorly drawn face:1.5), (fused fingers:1.5), (too many fingers:1.5), "
    "mutation, deformed, blurry, dehydrated, bad anatomy, bad proportions, "
    "extra limbs, cloned face, disfigured, gross proportions, malformed limbs, "
    "missing arms, missing legs, extra arms, extra legs, long neck"
)

def image_agent(prompt: str, filename: str, seed: int = 42, color: str = "#1a2a6c", font_name: str = "arial.ttf") -> str:
    """Генерирует картинку через SD или рисует цветную заглушку, если GPU нет."""
    pipe = get_pipe()
    if pipe:
        # генерация...
        image = pipe(
            prompt=prompt,
            negative_prompt=NEGATIVE_PROMPT,
            num_inference_steps=25,
            guidance_scale=7.0,
            height=512,
            width=512,
            generator=torch.Generator(device="cuda").manual_seed(seed)
        ).images[0]
        image.save(filename)
        return filename
    
    # Fallback: заглушка
    width, height = 800, 600
    img = Image.new("RGB", (width, height), color=color)
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype(font_name, 40)
    except Exception:
        font = ImageFont.load_default()
    label = prompt[:30] + "..." if len(prompt) > 30 else prompt
    bbox = draw.textbbox((0, 0), label, font=font)
    x = (width - (bbox[2] - bbox[0])) // 2
    y = (height - (bbox[3] - bbox[1])) // 2
    draw.text((x, y), label, fill="white", font=font)
    img.save(filename)
    return filename

# ============================================================
# 3. ПОИСК КАРТИНОК (Stock)
# ============================================================

def stock_agent(query: str, filename: str) -> str:
    """Ищет изображение через ddgs и скачивает его, конвертируя в PNG."""
    print(f"   🔍 [STOCK] Ищу: {query}")
    try:
        with DDGS() as ddgs:
            results = ddgs.images(query, max_results=5)
            if not results:
                print(f"   ⚠️ [STOCK] Ничего не найдено: {query}")
                return None
            print(f"   ✅ [STOCK] Найдено {len(results)} результатов")
            for r in results:
                url = r.get('image')
                if not url:
                    continue
                # --- ФИЛЬТР МАГАЗИНОВ ---
                blocked_domains = ["ozon.ru", "wildberries.ru", "avito.ru", "market.yandex.ru", "aliexpress.ru"]
                if any(domain in url for domain in blocked_domains):
                    print(f"   ⚠️ [STOCK] Пропускаю магазин: {url[:50]}...")
                    continue
                # -------------------------
                try:
                    img_response = requests.get(url, timeout=30)
                    img_response.raise_for_status()
                    content_type = img_response.headers.get("Content-Type", "")
                    if not content_type.startswith("image/"):
                        continue
                    
                    img = Image.open(io.BytesIO(img_response.content))
                    img = img.convert("RGB")
                    img.save(filename, "PNG")
                    
                    print(f"   ✅ [STOCK] Скачано: {url[:60]}...")
                    return filename
                except Exception as e:
                    print(f"   ⚠️ [STOCK] Ошибка с ссылкой: {e}")
                    continue
            print(f"   ⚠️ [STOCK] Не удалось скачать картинку: {query}")
            return None
    except Exception as e:
        print(f"   ⚠️ [STOCK] Ошибка поиска: {e}")
        return None

# ============================================================
# 4. ПОСТРОЕНИЕ ГРАФИКОВ (Diagram)
# ============================================================

def _clean_numeric_data(data_list: list) -> list:
    """Вспомогательная функция: очищает данные от процентов и строк."""
    clean_list = []
    for val in data_list:
        if isinstance(val, str):
            val = val.replace("%", "").replace(" ", "").strip()
            try:
                val = float(val)
            except ValueError:
                val = 0
        clean_list.append(val)
    return clean_list

def diagram_agent(data: dict, filename: str, bg_color: str = "#ffffff", text_color: str = "#000000", font_name: str = "arial.ttf"):
    # ЗАЩИТА: если пришла строка — превращаем в заглушку
    if not isinstance(data, dict):
        print(f"   ⚠️ [DIAGRAM] Данные не словарь, рисую заглушку.")
        image_agent("График (нет данных)", filename, color=bg_color, font_name=font_name)
        return filename
    
    chart_type = data.get("chart_type", "bar")
    title = data.get("title", "График")
    print(f"   📊 [DIAGRAM] Обработка графика: {title} ({chart_type})")

    # --- КРУГОВАЯ ДИАГРАММА (PNG) ---
    if chart_type == "pie":
        categories = data.get("categories", [])
        series = data.get("series", [])
        
        # Защита: если series — список чисел, оборачиваем в одну серию
        if series and all(isinstance(x, (int, float)) for x in series):
            series = [{"name": "Данные", "data": series}]
        
        if not categories or not series:
            # Заглушка
            fig, ax = plt.subplots(figsize=(8, 6), facecolor=bg_color)
            ax.set_facecolor(bg_color)
            ax.text(0.5, 0.5, "Нет данных для диаграммы", ha='center', va='center', fontsize=20, color=text_color, transform=ax.transAxes)
            plt.tight_layout()
            plt.savefig(filename, dpi=100, facecolor=bg_color)
            plt.close(fig)
            print(f"   ⚠️ [DIAGRAM] Нет данных для pie, сохранена заглушка: {filename}")
            return filename
        
        try:
            values = _clean_numeric_data(series[0].get("data", []))
            fig, ax = plt.subplots(figsize=(8, 6), facecolor=bg_color)
            ax.set_facecolor(bg_color)
            ax.pie(
                values,
                labels=categories,
                autopct='%1.1f%%',
                textprops={'color': text_color, 'fontsize': 12},
                startangle=90
            )
            ax.set_title(title, fontsize=14, color=text_color)
            plt.tight_layout()
            plt.savefig(filename, dpi=100, facecolor=bg_color)
            plt.close(fig)
            print(f"   ✅ [DIAGRAM] Круговая диаграмма сохранена: {filename}")
            return filename
        except Exception as e:
            print(f"   ⚠️ [DIAGRAM] Ошибка в pie: {e}")
            # Заглушка
            fig, ax = plt.subplots(figsize=(8, 6), facecolor=bg_color)
            ax.set_facecolor(bg_color)
            ax.text(0.5, 0.5, "Ошибка в данных", ha='center', va='center', fontsize=20, color=text_color, transform=ax.transAxes)
            plt.tight_layout()
            plt.savefig(filename, dpi=100, facecolor=bg_color)
            plt.close(fig)
            return filename
    # ---------------------------------

    # --- МАТЕМАТИЧЕСКАЯ ФУНКЦИЯ (плавная кривая) ---
    if chart_type == "function":
        formula = data.get("formula", "sin(x)")
        x_min = data.get("x_min", -10)
        x_max = data.get("x_max", 10)
        
        allowed = {
            'sin': np.sin, 'cos': np.cos, 'tan': np.tan,
            'sqrt': np.sqrt, 'log': np.log, 'exp': np.exp,
            'abs': np.abs, 'pi': np.pi, 'e': np.e
        }
        
        x = np.linspace(x_min, x_max, 1000)
        allowed['x'] = x
        
        try:
            y = eval(formula, {"__builtins__": {}}, allowed)
        except Exception as e:
            print(f"   ⚠️ [DIAGRAM] Ошибка в формуле '{formula}': {e}")
            y = np.zeros_like(x)
        
        # Рисуем график функции и возвращаем файл
        fig, ax = plt.subplots(figsize=(8, 6), facecolor=bg_color)
        ax.set_facecolor(bg_color)
        ax.plot(x, y, color="#4A90E2", linewidth=2)
        ax.set_title(title, fontsize=14, color=text_color)
        ax.set_xlabel(data.get("x_label", "X"), fontsize=10, color=text_color)
        ax.set_ylabel(data.get("y_label", "Y"), fontsize=10, color=text_color)
        ax.grid(True, alpha=0.3)
        
        plt.tight_layout()
        plt.savefig(filename, dpi=100, facecolor=bg_color)
        plt.close(fig)
        print(f"   ✅ [DIAGRAM] Функция '{formula}' сохранена: {filename}")
        return filename
    # ------------------------------------------------
    # --- ПЛАВНАЯ КРИВАЯ (smooth) ---
    if chart_type == "smooth":
        x_label = data.get("x_label", "")
        y_label = data.get("y_label", "")
        categories = data.get("categories", [])
        series = data.get("series", [])
        
        if not categories or not series:
            # Если данных нет — рисуем заглушку
            fig, ax = plt.subplots(figsize=(8, 6), facecolor=bg_color)
            ax.set_facecolor(bg_color)
            ax.text(0.5, 0.5, "Нет данных для графика", ha='center', va='center', fontsize=20, color=text_color, transform=ax.transAxes)
            plt.tight_layout()
            plt.savefig(filename, dpi=100, facecolor=bg_color)
            plt.close(fig)
            return filename
        
        try:
            x = np.array([float(val) for val in categories])
            y = np.array([float(val) for val in series[0].get("data", [])])
            
            # Удаляем дубликаты по X (оставляем первое вхождение)
            _, unique_idx = np.unique(x, return_index=True)
            x = x[unique_idx]
            y = y[unique_idx]
            
            # Сортируем по X (важно для сплайна)
            sort_idx = np.argsort(x)
            x = x[sort_idx]
            y = y[sort_idx]
            
            # Создаём плавную кривую через сплайн
            if len(x) >= 4:
                spline = make_interp_spline(x, y, k=3)
                x_new = np.linspace(x.min(), x.max(), 300)
                y_new = spline(x_new)
            else:
                # Если точек мало — просто соединяем линией
                x_new = x
                y_new = y
            
            fig, ax = plt.subplots(figsize=(8, 6), facecolor=bg_color)
            ax.set_facecolor(bg_color)
            ax.plot(x_new, y_new, color="#4A90E2", linewidth=2)
            ax.scatter(x, y, color="#4A90E2", s=50)  # Показываем исходные точки
            ax.set_title(title, fontsize=14, color=text_color)
            ax.set_xlabel(x_label, fontsize=10, color=text_color)
            ax.set_ylabel(y_label, fontsize=10, color=text_color)
            ax.grid(True, alpha=0.3)
            
            plt.tight_layout()
            plt.savefig(filename, dpi=100, facecolor=bg_color)
            plt.close(fig)
            print(f"   ✅ [DIAGRAM] Плавная кривая сохранена: {filename}")
            return filename
        except Exception as e:
            print(f"   ⚠️ [DIAGRAM] Ошибка в smooth: {e}")
            # Если ошибка — рисуем заглушку
            fig, ax = plt.subplots(figsize=(8, 6), facecolor=bg_color)
            ax.set_facecolor(bg_color)
            ax.text(0.5, 0.5, "Ошибка в данных", ha='center', va='center', fontsize=20, color=text_color, transform=ax.transAxes)
            plt.tight_layout()
            plt.savefig(filename, dpi=100, facecolor=bg_color)
            plt.close(fig)
            return filename
    # ------------------------------------------------
    # Для line и bar рисуем через matplotlib

    fig, ax = plt.subplots(figsize=(8, 6), facecolor=bg_color)
    ax.set_facecolor(bg_color)

    x_label = data.get("x_label", "")
    y_label = data.get("y_label", "")
    categories = data.get("categories", [])
    series = data.get("series", [])
    
    # Обратная совместимость
    if not series and "x_data" in data and "y_data" in data:
        categories = data["x_data"]
        series = [{"name": "Данные", "data": data["y_data"]}]

    if not categories or not series:
        ax.text(0.5, 0.5, "Нет данных для графика", ha='center', va='center', fontsize=20, color=text_color, transform=ax.transAxes)
    else:
        clean_series = []
        for s in series:
            # ЗАЩИТА: если элемент series — строка
            if isinstance(s, str):
                s = {"name": "Данные", "data": [s]}
            # ЗАЩИТА: если элемент series — список (просто массив чисел)
            elif isinstance(s, list):
                s = {"name": "Данные", "data": s}
            # ЗАЩИТА: если элемент series — не словарь (на всякий случай)
            elif not isinstance(s, dict):
                s = {"name": "Данные", "data": []}
            # --- ОТЛАДКА ---
            print(f"   🔍 [DEBUG] categories={categories}")
            print(f"   🔍 [DEBUG] series={series}")
            print(f"   🔍 [DEBUG] clean_series={clean_series}")
            # ---------------
            clean_series.append({
                "name": s.get("name", "Серия"), 
                "data": _clean_numeric_data(s.get("data", []))
            })
        # --- ЗАЩИТА: если данных нет — рисуем заглушку ---
        if not clean_series or all(len(s["data"]) == 0 for s in clean_series):
            ax.text(0.5, 0.5, "Нет данных для графика", ha='center', va='center', fontsize=20, color=text_color, transform=ax.transAxes)
            plt.tight_layout()
            plt.savefig(filename, dpi=100, facecolor=bg_color)
            plt.close(fig)
            print(f"   ⚠️ [DIAGRAM] Нет данных для bar/line, сохранена заглушка: {filename}")
            return filename
        # ---------------------------------------------------
        if chart_type == "line":
            for s in clean_series:
                ax.plot(categories, s["data"], marker='o', label=s["name"], linewidth=2)
            ax.legend(facecolor=bg_color, edgecolor=text_color, labelcolor=text_color)
        else: # bar
            x = np.arange(len(categories))
            width = 0.8 / len(clean_series)
            for i, s in enumerate(clean_series):
                offset = (i - len(clean_series)/2 + 0.5) * width
                bars = ax.bar(x + offset, s["data"], width, label=s["name"])
                for bar in bars:
                    yval = bar.get_height()
                    ax.text(bar.get_x() + bar.get_width()/2, yval, str(int(yval)) if yval.is_integer() else str(yval), ha='center', va='bottom', fontsize=9, color=text_color)
            ax.set_xticks(x)
            ax.set_xticklabels(categories)
            ax.legend(facecolor=bg_color, edgecolor=text_color, labelcolor=text_color)

        ax.set_title(title, fontsize=14, color=text_color)
        ax.set_xlabel(x_label, fontsize=10)
        ax.set_ylabel(y_label, fontsize=10)

    plt.tight_layout()
    plt.savefig(filename, dpi=100, facecolor=bg_color)
    plt.close(fig)
    print(f"   ✅ [DIAGRAM] Сохранено как картинка: {filename}")
    return filename

# ============================================================
# 5. АГЕНТ-СТИЛИСТ
# ============================================================

def stylist_agent(user_request: str) -> dict:
    """Анализирует промпт и подбирает оформление презентации."""
    prompt = ChatPromptTemplate.from_messages([
                ("system", """Ты — креативный дизайнер презентаций. Верни ТОЛЬКО валидный JSON.

        Формат:
        {{
            "background_color": "#rrggbb",
            "text_color": "#rrggbb",
            "placeholder_color": "#rrggbb",
            "font_name": "arial.ttf",
            "font_size_title": 32,
            "font_size_body": 18,
            "style_prompt": "общий стиль для картинок (на английском)"
        }}

        ПРАВИЛА:
        1. Учитывай пожелания пользователя, если они есть.
        2. Если не указано — подбери по теме, аудитории и настроению.
        3. Не используй одни и те же цвета для разных тем.
        4. Контраст: тёмный фон → светлый текст, светлый фон → тёмный текст.
        5. style_prompt: опиши стиль для картинок (например, "photorealistic, cinematic, dark cosmic", "flat vector, bright colors, cartoon", "vintage, sepia, historical").
        6. ВАЖНО: верни РОВНО ОДИН объект (не список, не массив). Не предлагай несколько вариантов — только один финальный стиль.
        
        Шрифты (только из списка):
        - "arial.ttf"
        - "calibri.ttf"
        - "times.ttf"
        - "georgia.ttf"
        - "verdana.ttf"
        - "tahoma.ttf"
        - "trebuchet.ttf"

        Размеры: title — 28–36, body — 16–20.

        Никаких пояснений до или после JSON."""),
        ("user", "{input}")
    ])
    
    chain = prompt | llm | StrOutputParser()
    response = chain.invoke({"input": user_request})
    json_match = re.search(r'\{.*\}', response, re.DOTALL)
    if not json_match:
        raise ValueError(f"Стилист не вернул JSON. Ответ: {response}")
    
    json_str = json_match.group()
    
    # --- ЧИСТКА ОТ НЕВИДИМЫХ СИМВОЛОВ ---
    json_str = json_str.replace('\u00A0', ' ')
    json_str = json_str.replace('\u200B', '')
    json_str = json_str.replace('\uFEFF', '')
    json_str = json_str.replace('\u2028', ' ')
    json_str = json_str.replace('\u2029', ' ')
    json_str = json_str.replace('\u2018', "'")
    json_str = json_str.replace('\u2019', "'")
    json_str = json_str.replace('\u201C', '"')
    json_str = json_str.replace('\u201D', '"')
    json_str = re.sub(r'\s+([,:])', r'\1', json_str)
    # --------------------------------------------------
    
    try:
        data = json.loads(json_str)
    except json.JSONDecodeError as e:
        print(f"   ❌ [JSON-STYLIST] Ошибка в позиции {e.pos}. Фрагмент: ...{json_str[max(0, e.pos-50):e.pos+50]}...")
        raise ValueError(f"Ошибка парсинга JSON стилиста: {e}. Ответ: {response}")

    # --- ЗАЩИТА: если стилист вернул список, берём первый элемент ---
    if isinstance(data, list):
        if not data:
            raise ValueError("Стилист вернул пустой список.")
        print(f"   ⚠️ [STYLIST] Модель вернула список из {len(data)} вариантов. Беру первый.")
        data = data[0]
    # --------------------------------------------------------------

    return data

# ============================================================
# 6. АГЕНТ-ТЕКСТОВИК
# ============================================================

def text_agent(user_request: str) -> dict:
    """Генерирует структуру презентации с английскими промптами для картинок."""
    prompt = ChatPromptTemplate.from_messages([
    ("system", """Ты — генератор презентаций. Верни ТОЛЬКО валидный JSON, без пояснений.

    Формат:
    {{
        "title_mode": "default" | "none" | "standard",
        "first_slide_is_title": true | false,
        "presentation_title": "Название",
        "title_slide_content": "Автор, город, дата (если указаны)",
        "slides": [
            {{"title": "Заголовок", "content": "Текст", "visual_type": "generated|stock|diagram|table|none", "visual_data": "данные"}}
        ]
    }}

    КРИТИЧЕСКОЕ ПРАВИЛО:
    - Не используй переносы строк (Enter) и LaTeX-символы (\\n, \\pi, \\frac) внутри значений.
    - Весь текст — в одну строку.

    ТИТУЛЬНЫЙ ЛИСТ:
    1. Не говорили про титульный → title_mode: "default", first_slide_is_title: false.
    2. Первый слайд в списке — «титульный» → title_mode: "none", first_slide_is_title: true.
    3. Отдельно просят титульный, темы с 1-го → title_mode: "standard", first_slide_is_title: false.
    4. Сказали «без титульного» → title_mode: "none", first_slide_is_title: false.
    (Если указан автор/город — запиши в title_slide_content).

    СЛАЙДЫ:
    - Заголовки: до 9 слов, без точек и двоеточий.
    - content: если указано количество предложений — следуй; иначе 6-7.
    - visual_type:
      - "generated" — художественная картинка (промпт на английском, до 10 слов). 
        Используй по умолчанию для всех текстовых слайдов, если пользователь не просил иное.
      - "stock" — точная схема/портрет (запрос на русском).
      - "diagram" — график (объект с chart_type: bar|line|smooth|function|pie, title, и данными).
      - "table" — таблица (объект с columns, rows, title).
      - "none" — без картинки. Используй ТОЛЬКО если пользователь явно просит слайд без картинки.
    - ВАЖНО: «схему» или «принцип работы» → stock, а не diagram.

    ПРАВИЛО ПРИОРИТЕТА (ОЧЕНЬ ВАЖНО):
    - Если пользователь ЯВНО назвал тип визуала для слайда (например, «пай», «круговая», «функция», «график», «таблица», «схема»), используй ИМЕННО ЭТОТ тип, даже если он кажется менее логичным.
    - Пример: «1 слайд — функция, 2 — диаграмма, 3 — пай» → слайд 1: chart_type="function", слайд 2: chart_type="bar", слайд 3: chart_type="pie".
    - Если пользователь НЕ назвал тип явно — выбери САМ, исходя из данных и логики.

    ПРАВИЛО ДЛЯ "table":
    visual_data = {{"columns": [...], "rows": [[...], [...]], "title": "..."}}
    Количество элементов в строке = количеству столбцов.
    ВАЖНО: для таблиц с МНОГИМИ строками (например, температура по городам и дням, продажи по месяцам и категориям) используй ШИРОКИЙ формат:
        - города/категории — в СТРОКАХ
        - дни/месяцы — в СТОЛБЦАХ
        Пример: columns = ["Город", "Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"], rows = [["Москва", "12", "14", ...], ["Санкт-Петербург", "16", ...]]
        НЕ используй длинный формат (каждый день — отдельная строка), если можно использовать широкий!

    ПРАВИЛО ДЛЯ "diagram":
    visual_data = {{
        "chart_type": "bar" | "line" | "smooth" | "function" | "pie",
        "title": "Название графика",
        ... (поля зависят от chart_type, см. ниже)
    }}

    --- Для chart_type "bar" / "line" / "smooth" ---
    visual_data = {{
        "chart_type": "bar" | "line" | "smooth",
        "title": "Название",
        "x_label": "Ось X",
        "y_label": "Ось Y",
        "categories": ["Категория 1", "Категория 2", ...],
        "series": [{{"name": "Название серии", "data": [число1, число2, ...]}}]
    }}
    ВАЖНО: series — это ВСЕГДА список словарей, а не список чисел!
    Количество чисел в "data" ДОЛЖНО совпадать с количеством "categories".

    --- Для chart_type "function" ---
    visual_data = {{
        "chart_type": "function",
        "title": "Название",
        "formula": "sin(x)",
        "x_min": -10,
        "x_max": 10,
        "x_label": "X",
        "y_label": "Y"
    }}
    Формулы: "sin(x)", "cos(x)", "x**2", "1/x", "sqrt(x)", "log(x)", "exp(x)".
    ВАЖНО: для "function" НЕ ИСПОЛЬЗУЙ "categories" и "series"!

    --- Для chart_type "pie" ---
    visual_data = {{
        "chart_type": "pie",
        "title": "Название",
        "categories": ["Сектор 1", "Сектор 2", ...],
        "series": [{{"name": "Данные", "data": [значение1, значение2, ...]}}]
    }}
    ВАЖНО: для "pie" ОБЯЗАТЕЛЬНО нужны "categories" и "series" (как для "bar")!
    "function" НЕ ИСПОЛЬЗУЙ для "pie"!

    ПРИМЕР ДЛЯ "bar":
    visual_data = {{
        "chart_type": "bar",
        "title": "Продажи по кварталам",
        "x_label": "Квартал",
        "y_label": "Продажи",
        "categories": ["Q1", "Q2", "Q3", "Q4"],
        "series": [{{"name": "Продажи", "data": [150, 220, 180, 300]}}]
    }}

    ВАЖНО ДЛЯ ДЕТЕЙ:
    Если аудитория — дети (малыши, школьники), НЕ используй "diagram". Только "generated" или "none"."""),
    ("user", "{input}")
])
    
    chain = prompt | llm | StrOutputParser()
    response = chain.invoke({"input": user_request})
    
    
    json_match = re.search(r'\{.*\}', response, re.DOTALL)
    if not json_match:
        raise ValueError(f"Текстовик не вернул JSON. Ответ: {response}")
    
    json_str = json_match.group()
    
    # --- ЧИСТКА ОТ НЕВИДИМЫХ СИМВОЛОВ ---
    # Убираем неразрывные пробелы, zero-width space, BOM и т.п.
    json_str = json_str.replace('\u00A0', ' ')   # неразрывный пробел
    json_str = json_str.replace('\u200B', '')    # zero-width space
    json_str = json_str.replace('\uFEFF', '')    # BOM
    json_str = json_str.replace('\u2028', ' ')   # line separator
    json_str = json_str.replace('\u2029', ' ')   # paragraph separator
    # Убираем пробелы перед запятыми и двоеточиями (на всякий случай)
    json_str = re.sub(r'\s+([,:])', r'\1', json_str)
    # --------------------------------------------------
    
    try:
        data = json.loads(json_str)
    except json.JSONDecodeError as e:
        raise ValueError(f"Ошибка парсинга JSON текстовика: {e}. Ответ: {response}")
    
    return data

# ============================================================
# 7. КОНТРОЛЛЕР (Проверка данных)
# ============================================================

def controller_agent(data: dict, user_request: str = "") -> dict:
    """Контроллер: проверяет данные от текстовика и исправляет ошибки."""
    print("   🛡️ Контроллер проверяет данные...")
    
    # --- ПРИНУДИТЕЛЬНОЕ ОТКЛЮЧЕНИЕ ТИТУЛЬНОГО ---
    if any(phrase in user_request.lower() for phrase in ["без титульного", "титульный не нужен", "без титула", "не нужен титульный"]):
        if data.get("title_mode") != "none":
            print("   ⚠️ Контроллер: Пользователь просил без титульного. Исправляю title_mode='none'.")
            data["title_mode"] = "none"
            data["first_slide_is_title"] = False
    # --------------------------------------------

    # --- ПРОВЕРКА ЛОГИЧЕСКОГО КОНФЛИКТА ТИТУЛЬНОГО ---
    title_mode = data.get("title_mode")
    first_slide_is_title = data.get("first_slide_is_title")
    
    if title_mode == "standard" and first_slide_is_title:
        print("   ⚠️ Контроллер: Конфликт! title_mode='standard' и first_slide_is_title=True одновременно.")
        print("   🔧 Исправляю: отключаю first_slide_is_title, слайды не трогаю.")
        data["first_slide_is_title"] = False
    # ---------------------------------------------------

    # --- ЦИКЛ ПО СЛАЙДАМ ---
    for i, slide in enumerate(data.get("slides", [])):
        visual_type = slide.get("visual_type", "none")
        visual_data = slide.get("visual_data", "")
        
        # --- ОТЛАДКА: смотрим, что приходит для таблиц ---
        if visual_type == "table":
            print(f"   🔍 [DEBUG] Слайд {i+1}. visual_type={visual_type}, visual_data (первые 200 символов)={str(visual_data)[:200]}")
        # -------------------------------------------------
        
        # --- ПАРСИНГ HTML-ТАБЛИЦЫ ---
        if visual_type == "table" and isinstance(visual_data, str) and "<table>" in visual_data:
            print(f"   🔄 Контроллер: Парсю HTML-таблицу для слайда {i+1}.")
            import re
            rows_html = re.findall(r'<tr>(.*?)</tr>', visual_data, re.DOTALL)
            parsed_rows = []
            for row_html in rows_html:
                cells = re.findall(r'<td[^>]*>(.*?)</td>', row_html, re.DOTALL)
                if cells:
                    parsed_rows.append([c.strip() for c in cells])
            
            if parsed_rows:
                columns = parsed_rows[0]
                rows = parsed_rows[1:]
                slide["visual_data"] = {
                    "columns": columns,
                    "rows": rows,
                    "title": "Таблица"
                }
                print(f"   ✅ Контроллер: HTML-таблица распарсена ({len(rows)} строк, {len(columns)} столбцов).")
        # ----------------------------------------------------------------------
        
        # --- ПРИНУДИТЕЛЬНОЕ ОПРЕДЕЛЕНИЕ МАТЕМАТИЧЕСКОЙ ФУНКЦИИ ---
        if visual_type == "diagram":
            title_lower = slide.get("title", "").lower()
            formula = None
            
            if "синусоид" in title_lower or "sin" in title_lower:
                formula = "sin(x)"
            elif "косинус" in title_lower or "cos" in title_lower:
                formula = "cos(x)"
            elif "парабол" in title_lower or "x**2" in title_lower or "x^2" in title_lower:
                formula = "x**2"
            elif "гипербол" in title_lower or "1/x" in title_lower:
                formula = "1/x"
            elif "логарифм" in title_lower or "log" in title_lower:
                formula = "log(x)"
            elif "экспонент" in title_lower or "exp" in title_lower:
                formula = "exp(x)"
            
            if formula:
                print(f"   🔄 Контроллер: Слайд {i+1}. Определена функция '{formula}'. Меняю на function.")
                slide["visual_data"] = {
                    "chart_type": "function",
                    "title": slide.get("title", "График"),
                    "formula": formula,
                    "x_min": -10,
                    "x_max": 10,
                    "x_label": "X",
                    "y_label": "Y"
                }
        # -----------------------------------------------------------
        
        # Проверяем только промпты для Stable Diffusion
        if visual_type == "generated":
            words = visual_data.split()
            if len(words) > 15:
                print(f"   ⚠️ Контроллер: Слайд {i+1}. Промпт слишком длинный ({len(words)} слов). Прошу текстовика исправить...")
                fix_prompt = f"""Твой предыдущий промпт для Stable Diffusion был слишком длинным: "{visual_data}".
                Модель понимает максимум 77 токенов (около 15 слов). 
                Перепиши его КОРОЧЕ (не более 10-12 слов), оставив только ключевые теги через запятую.
                Верни ТОЛЬКО новый промпт, без кавычек и пояснений."""
                new_prompt_response = llm.invoke(fix_prompt)
                new_prompt = new_prompt_response.content.strip()
                slide["visual_data"] = new_prompt
                print(f"   ✅ Контроллер: Промпт исправлен -> {new_prompt}")
    
    return data


# ============================================================
# 8. АГЕНТ-СБОРЩИК
# ============================================================

def hex_to_rgb(hex_color: str) -> tuple:
    """Преобразует HEX в RGB."""
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i:i+2], 16) for i in (0, 2, 4))

def builder_agent(data: dict, style: dict, filename: str = "presentation.pptx") -> str:
    """Создаёт .pptx с текстом и сгенерированными картинками."""
    
    title_mode = data.get("title_mode", "default")
    first_slide_is_title = data.get("first_slide_is_title", False)
    presentation_title = data.get("presentation_title", "Презентация")
    slides = data.get("slides", [])
    
    bg_color = style.get("background_color", "#ffffff")
    text_color = style.get("text_color", "#000000")
    placeholder_color = style.get("placeholder_color", "#cccccc")
    font_name = style.get("font_name", "arial.ttf")
    
    img_dir = "images"
    os.makedirs(img_dir, exist_ok=True)
    
    prs = Presentation()
    prs.slide_width = Inches(13.33)
    prs.slide_height = Inches(7.5)
    
    def apply_background(slide):
        background = slide.background
        fill = background.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor(*hex_to_rgb(bg_color))
    
    def apply_text_color(shape):
        if not shape.has_text_frame:
            return
        for paragraph in shape.text_frame.paragraphs:
            for run in paragraph.runs:
                run.font.color.rgb = RGBColor(*hex_to_rgb(text_color))
    
    slide_counter = 0
    
    # ========================================================
    # 1. ПРОВЕРКА НАЛИЧИЯ ТИТУЛЬНОГО ЛИСТА
    # ========================================================
    
    title_slide_content = data.get("title_slide_content", "")
    
    # 1.1. Титульный лист по умолчанию (default) или отдельный (standard)
    if title_mode in ["default", "standard"]:
        slide = prs.slides.add_slide(prs.slide_layouts[0])
        apply_background(slide)
        slide.shapes.title.text = presentation_title
        apply_text_color(slide.shapes.title)
        
        if len(slide.placeholders) > 1:
            slide.placeholders[1].text = title_slide_content
            apply_text_color(slide.placeholders[1])
                
        slide_counter += 1

    # 1.2. Титульный лист уже включен в список слайдов пользователем (first_slide_is_title)
    elif first_slide_is_title and slides:
        slide_data = slides.pop(0)
        title_text = slide_data.get("title", presentation_title).strip()
        
        slide = prs.slides.add_slide(prs.slide_layouts[0])
        apply_background(slide)
        slide.shapes.title.text = title_text
        apply_text_color(slide.shapes.title)
        
        if len(slide.placeholders) > 1:
            slide.placeholders[1].text = title_slide_content
            apply_text_color(slide.placeholders[1])
            
        slide_counter += 1
    
    # ========================================================
    # 2. ОСНОВНОЙ ЦИКЛ ПО СЛАЙДАМ (только контент)
    # ========================================================
    
    for i, slide_data in enumerate(slides):
        
        # 2.1. Создание обычного тематического слайда
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        apply_background(slide)
        title = slide.shapes.title
        
        title.left = Inches(0.5)
        title.top = Inches(0.2)
        title.width = Inches(12.33)
        title.height = Inches(1.2)
        
        title.text = slide_data.get("title", f"Слайд {i+1}")
        apply_text_color(title)
        
        # 2.1.1. Динамический шрифт заголовка
        title_text_len = len(slide_data.get("title", ""))
        title_font_size = 36
        if title_text_len > 45:
            title_font_size = 28
        elif title_text_len > 35:
            title_font_size = 32
            
        for paragraph in title.text_frame.paragraphs:
            for run in paragraph.runs:
                run.font.size = Pt(title_font_size)
        
        # 2.2. Выбор визуала
        visual_type = slide_data.get("visual_type", "none")
        visual_data = slide_data.get("visual_data", "")
        img_filename = os.path.join(img_dir, f"slide_{i+1}.png")
        image_added = False
        
        # --- ПРОВЕРКА КЭША (только для generated/stock) ---
        # Для diagram/table/function кэш не используем — данные могли измениться
        use_cache = visual_type in ("generated", "stock") and os.path.exists(img_filename)
        
        if use_cache:
            print(f"   ✅ [CACHE] Слайд {i+1}. Использую готовую картинку.")
            image_added = True
        else:
            if visual_type == "generated":
                style_prompt = style.get("style_prompt", "")
                full_prompt = f"{visual_data}, {style_prompt}" if style_prompt else visual_data
                print(f"   🎨 [SD] Слайд {i+1}: {full_prompt[:60]}...")
                image_agent(full_prompt, img_filename, seed=42 + i, color=placeholder_color, font_name=font_name)
                image_added = True
                
            elif visual_type == "stock":
                print(f"   🖼️ [STOCK] Слайд {i+1}: {visual_data}")
                result = stock_agent(visual_data, img_filename)
                if result:
                    image_added = True
                    
            elif visual_type == "diagram":
                # Защита: если visual_data пришла строкой, а не словарем
                if not isinstance(visual_data, dict):
                    print(f"   ⚠️ [DIAGRAM] Слайд {i+1}. Данные не словарь. Рисую заглушку.")
                    image_agent("График (нет данных)", img_filename, seed=42 + i, color=placeholder_color, font_name=font_name)
                    image_added = True
                else:
                    print(f"   📊 [DIAGRAM] Слайд {i+1}: {visual_data.get('title', 'График')}")
                    result = diagram_agent(visual_data, img_filename, bg_color=bg_color, text_color=text_color, font_name=font_name)
                    image_added = True
            elif visual_type == "table":
                # Защита: если visual_data не словарь — рисуем заглушку
                if not isinstance(visual_data, dict):
                    print(f"   ⚠️ [TABLE] Слайд {i+1}. Данные не словарь. Рисую заглушку.")
                    image_agent("Таблица (нет данных)", img_filename, seed=42 + i, color=placeholder_color, font_name=font_name)
                    image_added = True
                else:
                    print(f"   📋 [TABLE] Слайд {i+1}: {visual_data.get('title', 'Таблица')}")
                    
                    columns = visual_data.get("columns", [])
                    rows = visual_data.get("rows", [])
                    
                    if not columns or not rows:
                        print(f"   ⚠️ [TABLE] Слайд {i+1}. Нет данных для таблицы. Пропускаю.")
                        image_added = False
                    else:
                        # Создаём нативную таблицу
                        num_rows = len(rows) + 1  # +1 для заголовка
                        num_cols = len(columns)
                        
                        # --- ДИНАМИЧЕСКАЯ ШИРИНА СТОЛБЦОВ С ЛИМИТАМИ ---
                        max_widths = []
                        for col_idx in range(num_cols):
                            if col_idx == 0:
                                max_widths.append(3.5)  # лимит для первого столбца
                            else:
                                max_widths.append(2.5)  # лимит для остальных
                        
                        ideal_widths = []
                        for col_idx in range(num_cols):
                            texts_in_col = [str(columns[col_idx])] if col_idx < len(columns) else []
                            for row in rows:
                                if col_idx < len(row):
                                    texts_in_col.append(str(row[col_idx]))
                            max_len = max(len(t) for t in texts_in_col) if texts_in_col else 0
                            estimated_width = max_len * 0.12   # ← было 0.10, стало 0.12
                            ideal_widths.append(estimated_width)
                        
                        final_widths = []
                        for col_idx in range(num_cols):
                            w = min(ideal_widths[col_idx], max_widths[col_idx])
                            w = max(w, 0.8)   # было 0.6 → 0.8
                            final_widths.append(w)
                        
                        total_width = sum(final_widths)
                        slide_width = 12.33
                        
                        if total_width > slide_width:
                            ratio = slide_width / total_width
                            final_widths = [w * ratio for w in final_widths]
                            total_width = sum(final_widths)  # ← обновляем
                        
                        # Сохраняем актуальную ширину для блока 2.4
                        table_total_width = total_width
                        
                        # Создаём таблицу с расчётной шириной
                        left = Inches(0.5)
                        top = Inches(1.5)
                        # height не задаём жёстко — PowerPoint сам увеличит строки при переносе
                        table_shape = slide.shapes.add_table(num_rows, num_cols, left, top, Inches(sum(final_widths)), Inches(4.5))
                        table = table_shape.table

                        # --- ЦВЕТ ГРАНИЦ ТАБЛИЦЫ ---
                        from pptx.oxml.ns import qn
                        
                        # Устанавливаем ширину каждого столбца
                        for col_idx, w in enumerate(final_widths):
                            table.columns[col_idx].width = Inches(w)
                        
                        # Шрифт: чем больше столбцов, тем мельче
                        if num_cols <= 4:
                            font_size = 14
                        elif num_cols <= 6:
                            font_size = 12
                        else:
                            font_size = 10
                        # ------------------------------------------------
                        
                        # Заполняем заголовок
                        for col_idx, col_name in enumerate(columns):
                            cell = table.cell(0, col_idx)
                            cell.text = str(col_name)
                            for paragraph in cell.text_frame.paragraphs:
                                for run in paragraph.runs:
                                    run.font.bold = True
                                    run.font.size = Pt(font_size)
                                    run.font.color.rgb = RGBColor(*hex_to_rgb(text_color))
                            cell.fill.solid()
                            cell.fill.fore_color.rgb = RGBColor(*hex_to_rgb(bg_color))
                        
                        # Заполняем строки
                        for row_idx, row_data in enumerate(rows, start=1):
                            for col_idx in range(num_cols):
                                cell = table.cell(row_idx, col_idx)
                                cell_value = str(row_data[col_idx]) if col_idx < len(row_data) else ""
                                cell.text = cell_value
                                for paragraph in cell.text_frame.paragraphs:
                                    for run in paragraph.runs:
                                        run.font.size = Pt(font_size - 1)  # чуть мельче заголовка
                                        run.font.color.rgb = RGBColor(*hex_to_rgb(text_color))
                                cell.fill.solid()
                                cell.fill.fore_color.rgb = RGBColor(*hex_to_rgb(bg_color))
                        
                        # Цвет границ: контрастный к фону
                        # Если фон тёмный — границы светлые, если светлый — тёмные
                        bg_rgb = hex_to_rgb(bg_color)
                        # Яркость фона (0-255)
                        bg_brightness = (bg_rgb[0] * 299 + bg_rgb[1] * 587 + bg_rgb[2] * 114) / 1000
                        if bg_brightness < 128:
                            # Тёмный фон → светлые границы
                            border_color = "FFFFFF"
                        else:
                            # Светлый фон → тёмные границы
                            border_color = "000000"
                        
                        # Применяем границы ко всем ячейкам
                        for row in table.rows:
                            for cell in row.cells:
                                tcPr = cell._tc.get_or_add_tcPr()
                                # Добавляем границы (left, right, top, bottom)
                                for border_name in ["a:lnL", "a:lnR", "a:lnT", "a:lnB"]:
                                    # Удаляем старую границу, если есть
                                    for old in tcPr.findall(qn(border_name)):
                                        tcPr.remove(old)
                                    # Создаём новую
                                    ln = tcPr.makeelement(qn(border_name), {
                                        'w': '12700',  # толщина 1pt (в EMU)
                                        'cap': 'flat',
                                        'cmpd': 'sng',
                                        'algn': 'ctr'
                                    })
                                    solidFill = ln.makeelement(qn('a:solidFill'), {})
                                    srgbClr = solidFill.makeelement(qn('a:srgbClr'), {'val': border_color})
                                    solidFill.append(srgbClr)
                                    ln.append(solidFill)
                                    tcPr.insert(0, ln)
                        # ---------------------------------
                        image_added = False
        # -----------------------------------------------------------
        
        # 2.3. Вставка картинки (с сохранением пропорций)
        if image_added and os.path.exists(img_filename):
            try:
                img = Image.open(img_filename)
                img_w, img_h = img.size
                max_size = 5.0
                
                if img_w > img_h:
                    final_width = max_size
                    final_height = max_size * (img_h / img_w)
                else:
                    final_height = max_size
                    final_width = max_size * (img_w / img_h)
                
                slide.shapes.add_picture(
                    img_filename,
                    left=Inches(0.5),
                    top=Inches(1.5),
                    width=Inches(final_width),
                    height=Inches(final_height)
                )
            except Exception as e:
                print(f"   ⚠️ Не удалось обработать картинку: {e}")
        
        # 2.4. Вставка текста (всегда)
        content = slide_data.get("content", "")
                
        # --- ПРОВЕРКА: если таблица широкая, текст не вставляем ---
        table_is_wide = False
        if visual_type == "table" and table_total_width > 5.0:   # порог 5.0
            table_is_wide = True
        # --------------------------------------------------------
        
        if content and not table_is_wide:   # ← текст вставляется, только если таблица НЕ широкая
            base_size = 24 
            actual_font_size = base_size
            
            if len(content) > 400:
                actual_font_size = max(18, base_size - 4)
            elif len(content) > 250:
                actual_font_size = max(20, base_size - 2)
            
            textbox = slide.shapes.add_textbox(
                left=Inches(6),
                top=Inches(1.5),
                width=Inches(6.5),
                height=Inches(5.5)
            )
            tf = textbox.text_frame
            tf.word_wrap = True
            tf.vertical_anchor = 3
            
            p = tf.paragraphs[0]
            p.text = content
            for run in p.runs:
                run.font.size = Pt(actual_font_size)
            
            apply_text_color(textbox)
        
        slide_counter += 1
    
    prs.save(filename)
    return f"Презентация сохранена: {filename} ({slide_counter} слайдов, режим: {title_mode})"

# ============================================================
# 9. КООРДИНАТОР
# ============================================================

def coordinator(user_request: str, filename: str = "presentation.pptx") -> str:
    """Координирует работу всех агентов."""
    
    # --- ОЧИСТКА СТАРЫХ КАРТИНОК ---
    import shutil
    if os.path.exists("images"):
        shutil.rmtree("images")
    os.makedirs("images", exist_ok=True)
    # --------------------------------
    
    print("🎨 Агент-стилист подбирает оформление...")
    style = stylist_agent(user_request)
    print(f"   ✅ Фон: {style.get('background_color')}")
    print(f"   ✅ Текст: {style.get('text_color')}")
    print(f"   ✅ Шрифт: {style.get('font_name')}")
    
    print("📝 Агент-текстовик генерирует структуру...")
    data = text_agent(user_request)
    
    print(f"   ✅ title_mode: {data.get('title_mode')}")
    print(f"   ✅ first_slide_is_title: {data.get('first_slide_is_title')}")
    print(f"   ✅ title_slide_content: {data.get('title_slide_content')}") # <-- ВОТ ЭТА СТРОКА
    print(f"   ✅ Слайдов в списке: {len(data.get('slides', []))}")
    
    data = controller_agent(data, user_request)
    
    print("📦 Агент-сборщик собирает .pptx...")
    result = builder_agent(data, style, filename)
    print(f"   ✅ {result}")
    
        # Сохраняем данные для превью в Streamlit
    import json
    data["style"] = style
    with open("presentation_data.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        
    return result

# ============================================================
# 10. УТИЛИТЫ ДЛЯ РЕДАКТОРА (Регенерация слайдов)
# ============================================================

def regenerate_text(slide_data: dict, user_prompt: str = "") -> str:
    """Перегенерирует текст для одного слайда."""
    title = slide_data.get("title", "")
    old_content = slide_data.get("content", "")
    
    prompt = f"""Перепиши текст для слайда "{title}". 
    Старый текст: "{old_content}". 
    Пожелание пользователя: {user_prompt if user_prompt else 'Сделай текст более интересным'}.
    Верни ТОЛЬКО новый текст, без кавычек и заголовков."""
    
    response = llm.invoke(prompt)
    return response.content.strip()

def regenerate_image(slide_data: dict, user_prompt: str = "", filename: str = "temp_slide.png") -> str:
    """Перегенерирует картинку для одного слайда (с учётом типа визуала)."""
    visual_type = slide_data.get("visual_type", "generated")
    visual_data = slide_data.get("visual_data", {})

    # --- ДЛЯ ГРАФИКОВ/ТАБЛИЦ/ФУНКЦИЙ: перерисовываем через diagram_agent ---
    if visual_type in ("diagram", "table", "function"):
        if os.path.exists(filename):
            os.remove(filename)
        if isinstance(visual_data, dict):
            diagram_agent(visual_data, filename, bg_color="#ffffff", text_color="#000000")
        else:
            image_agent("Нет данных", filename)
        return filename
    # -------------------------------------------------------------------

    # --- ДЛЯ КАРТИНОК (generated/stock): старый путь через SD/stock ---
    old_prompt = visual_data if isinstance(visual_data, str) else ""

    if user_prompt:
        fix_prompt = f"""Переведи пожелание пользователя на английский и преврати его в короткий промпт для Stable Diffusion (не более 10 слов, только ключевые теги через запятую).
        Пожелание: "{user_prompt}"
        Верни ТОЛЬКО промпт, без кавычек и пояснений."""
        response = llm.invoke(fix_prompt)
        user_prompt_en = response.content.strip()
        print(f"   🔄 Промпт переведён: {user_prompt_en}")
    else:
        user_prompt_en = ""

    # --- УДАЛЯЕМ СТАРЫЙ ФАЙЛ, ЧТОБЫ ПРИНУДИТЕЛЬНО ПЕРЕЗАПИСАТЬ ---
    if os.path.exists(filename):
        os.remove(filename)
    # -------------------------------------------------------------

    if visual_type == "stock":
        new_query = f"{old_prompt} {user_prompt}".strip()
        stock_agent(new_query, filename)
    else:
        new_prompt = f"{old_prompt}, {user_prompt_en}" if user_prompt_en else old_prompt
        image_agent(new_prompt, filename, seed=hash(new_prompt) % 100000)

    return filename

# ============================================================
# 11. ПЕРЕСБОРКА СТИЛЯ
# ============================================================

def restyle_presentation(data: dict, user_style_prompt: str, filename: str = "restyled_presentation.pptx") -> str:
    """Пересобирает презентацию с новым стилем, не трогая картинки."""
    print("🎨 Пересборка стиля...")
    
    # Просим стилиста подобрать новый стиль с учетом пожелания
    style_request = f"Пользователь хочет изменить стиль презентации. Пожелание: {user_style_prompt}. Тема: {data.get('presentation_title', '')}"
    new_style = stylist_agent(style_request)
    
    # Обновляем стиль в данных
    data["style"] = new_style
    
    # Пересобираем .pptx (картинки уже есть на диске, сборщик их не тронет)
    result = builder_agent(data, new_style, filename=filename)
    return result