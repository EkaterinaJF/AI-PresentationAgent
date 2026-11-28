import streamlit as st
import os
import json
import copy
import shutil
from presentation_agent import coordinator, regenerate_text, regenerate_image, builder_agent

st.set_page_config(page_title="AI Presentation Editor", page_icon="🤖", layout="wide")

# --- ИНИЦИАЛИЗАЦИЯ СОСТОЯНИЯ ---
if "user_request" not in st.session_state:
    st.session_state.user_request = ""
if "current_data" not in st.session_state:
    st.session_state.current_data = None
if "original_data" not in st.session_state:
    st.session_state.original_data = None

st.title("🤖 AI Генератор и Редактор Презентаций")

# --- ЭТАП 1: ВВОД ПРОМПТА ---
if st.session_state.current_data is None:
    st.markdown("Опишите, какую презентацию вы хотите, и нажмите «Сгенерировать».")
    user_request = st.text_area("Ваш запрос:", value=st.session_state.user_request, height=150)
    st.info("💡 Если нужна таблица, функция, график или диаграмма — укажите в промпте номер слайда (например: «3 слайд — таблица» или «2 слайд — функция»), а данные введёте позже в редакторе.")
    if st.button("🚀 Сгенерировать", type="primary"):
        if not user_request.strip():
            st.warning("Пожалуйста, введите запрос.")
        else:
            st.session_state.user_request = user_request
            with st.spinner("Агенты работают... (генерация картинок может занять время)"):
                try:
                    # Запускаем координатора
                    coordinator(user_request, filename="final_presentation.pptx")
                    
                    # Загружаем JSON в память
                    with open("presentation_data.json", "r", encoding="utf-8") as f:
                        data = json.load(f)
                    
                    st.session_state.current_data = data
                    st.session_state.original_data = copy.deepcopy(data)
                    
                    # --- СОЗДАЕМ БЭКАП КАРТИНОК ---
                    if os.path.exists("images"):
                        if os.path.exists("images_backup"):
                            shutil.rmtree("images_backup")
                        shutil.copytree("images", "images_backup")
                    # -------------------------------
                    
                    st.rerun()
                except Exception as e:
                        st.error(f"❌ Ошибка: {e}")
                        st.info("Проверьте логи в терминале.")

# --- ЭТАП 2: РЕДАКТОР СЛАЙДОВ ---
else:
    data = st.session_state.current_data
    
    st.success("✅ Презентация создана! Вы можете отредактировать слайды ниже.")
    st.markdown("### 📸 Редактор слайдов")
    
    for i, slide in enumerate(data.get("slides", [])):
        st.markdown(f"**Слайд {i+1}: {slide.get('title', 'Без заголовка')}**")
        
        # --- ВЫБОР ТИПА ВИЗУАЛА И ВВОД ДАННЫХ ---di
        current_type = slide.get("visual_type", "none")
        type_options = ["none", "generated", "stock", "diagram", "table"]
        selected_type = st.selectbox(
            "Тип визуала:",
            type_options,
            index=type_options.index(current_type) if current_type in type_options else 0,
            key=f"type_select_{i}"
        )
        
        if selected_type != current_type:
            slide["visual_type"] = selected_type
            slide["visual_data"] = {}
            st.rerun()
        
        # Поля для таблицы
        if selected_type == "table":
            st.markdown("**Введите данные таблицы:**")
            columns_input = st.text_input(
                "Столбцы (через запятую):",
                value=", ".join(slide.get("visual_data", {}).get("columns", [])),
                key=f"table_cols_{i}"
            )
            rows_input = st.text_area(
                "Строки (каждая строка — с новой линии, ячейки через запятую):",
                value="\n".join([", ".join(row) for row in slide.get("visual_data", {}).get("rows", [])]),
                key=f"table_rows_{i}"
            )
            if st.button("Применить таблицу", key=f"apply_table_{i}"):
                columns = [c.strip() for c in columns_input.split(",")]
                rows = [[c.strip() for c in row.split(",")] for row in rows_input.split("\n") if row.strip()]
                slide["visual_data"] = {"columns": columns, "rows": rows, "title": slide.get("title", "Таблица")}
                st.success("Таблица обновлена!")
                st.rerun()
        
        # Поля для диаграммы / функции
        elif selected_type == "diagram":
            st.markdown("**Введите данные графика:**")
            
            # Тип графика (включая function)
            # --- ИНИЦИАЛИЗАЦИЯ chart_type ИЗ ДАННЫХ ---
            current_chart_type = slide.get("visual_data", {}).get("chart_type", "bar")
            chart_options = ["bar", "line", "smooth", "function", "pie"]
            chart_type = st.selectbox(
                "Тип графика:",
                chart_options,
                index=chart_options.index(current_chart_type) if current_chart_type in chart_options else 0,
                key=f"chart_type_{i}"
            )
            # ------------------------------------------
            
            if chart_type == "function":
                # --- ПОЛЯ ДЛЯ ФОРМУЛЫ ---
                formula = st.text_input("Формула (например: sin(x)):", value=slide.get("visual_data", {}).get("formula", "sin(x)"), key=f"func_formula_{i}")
                col_min, col_max = st.columns(2)
                with col_min:
                    x_min = st.number_input("x_min:", value=slide.get("visual_data", {}).get("x_min", -10), key=f"func_xmin_{i}")
                with col_max:
                    x_max = st.number_input("x_max:", value=slide.get("visual_data", {}).get("x_max", 10), key=f"func_xmax_{i}")
                
                # Автосохранение
                slide["visual_data"] = {
                    "chart_type": "function",
                    "title": slide.get("title", "График"),
                    "formula": formula,
                    "x_min": x_min,
                    "x_max": x_max,
                    "x_label": "X",
                    "y_label": "Y"
                }
            else:
                # --- ПОЛЯ ДЛЯ ТОЧЕК (bar/line/smooth) ---
                # Названия осей
                col_x, col_y = st.columns(2)
                with col_x:
                    x_label = st.text_input("Название оси X:", value=slide.get("visual_data", {}).get("x_label", "X"), key=f"diag_xlabel_{i}")
                with col_y:
                    y_label = st.text_input("Название оси Y:", value=slide.get("visual_data", {}).get("y_label", "Y"), key=f"diag_ylabel_{i}")
                
                # Инициализация точек
                if f"points_list_{i}" not in st.session_state:
                    existing_cats = slide.get("visual_data", {}).get("categories", [])
                    existing_vals = slide.get("visual_data", {}).get("series", [{}])[0].get("data", []) if slide.get("visual_data", {}).get("series") else []
                    if existing_cats and existing_vals:
                        st.session_state[f"points_list_{i}"] = [{"x": str(x), "y": str(y)} for x, y in zip(existing_cats, existing_vals)]
                    else:
                        st.session_state[f"points_list_{i}"] = [{"x": "", "y": ""}, {"x": "", "y": ""}]
                points = st.session_state[f"points_list_{i}"]
                
                # --- ЗАГОЛОВКИ ПОЛЕЙ ЗАВИСЯТ ОТ ТИПА ---
                if chart_type == "pie":
                    label_x = "Сектор"
                    label_y = "Значение"
                else:
                    label_x = "X"
                    label_y = "Y"
                # -----------------------------------------
                
                st.markdown(f"**Точки ({label_x}, {label_y}):**")
                for j in range(len(points)):
                    col_x_val, col_y_val = st.columns(2)
                    with col_x_val:
                        points[j]["x"] = st.text_input(f"{label_x}{j+1}", value=points[j]["x"], key=f"point_x_{i}_{j}", label_visibility="collapsed", placeholder="например: 1.5")
                    with col_y_val:
                        points[j]["y"] = st.text_input(f"{label_y}{j+1}", value=points[j]["y"], key=f"point_y_{i}_{j}", label_visibility="collapsed", placeholder="например: 10")
                
                # Автосохранение
                valid_points = [p for p in points if p["x"] and p["y"]]
                if valid_points:
                    slide["visual_data"] = {
                        "chart_type": chart_type,
                        "title": slide.get("title", "График"),
                        "x_label": x_label,
                        "y_label": y_label,
                        "categories": [p["x"] for p in valid_points],
                        "series": [{"name": "Данные", "data": [p["y"] for p in valid_points]}]
                    }
                
                if st.button("➕ Добавить точку", key=f"add_point_{i}"):
                    st.session_state[f"points_list_{i}"].append({"x": "", "y": ""})
                    st.rerun()
        # ------------------------------------------
        
        col1, col2 = st.columns([1, 2])
        
        # --- ЛЕВАЯ КОЛОНКА (КАРТИНКА) ---
        with col1:
            img_path = f"images/slide_{i+1}.png"
            if os.path.exists(img_path):
                st.image(img_path, width=300)
            else:
                st.info("Нет картинки")
            
            img_prompt = st.text_input("Уточнить картинку:", key=f"img_prompt_{i}", placeholder="например: сделай ярче")
            
            col_img_1, col_img_2 = st.columns(2)
            with col_img_1:
                if st.button(f"🎨 Перегенерировать", key=f"btn_img_{i}"):
                    with st.spinner("Обновляю картинку..."):
                        try:
                            # Вызываем функцию перегенерации (она сама поймет тип визуала)
                            regenerate_image(slide, img_prompt, filename=img_path)
                            st.success("Обновлено!")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Ошибка: {e}")
            with col_img_2:
                if st.button(f"🔄 Откатить", key=f"btn_revert_img_{i}"):
                    try:
                        backup_path = f"images_backup/slide_{i+1}.png"
                        if os.path.exists(backup_path):
                            shutil.copy(backup_path, img_path)
                            # Также восстанавливаем текстовые данные слайда из снимка
                            orig_slide = st.session_state.original_data["slides"][i]
                            slide["visual_data"] = orig_slide.get("visual_data", "")
                            slide["visual_type"] = orig_slide.get("visual_type", "none")
                            st.success("Картинка откачена!")
                            st.rerun()
                        else:
                            st.warning("Бэкап для этого слайда не найден.")
                    except Exception as e:
                        st.error(f"Ошибка отката: {e}")
        
        # --- ПРАВАЯ КОЛОНКА (ТЕКСТ) ---
        with col2:
            text_prompt = st.text_input("Уточнить текст:", key=f"text_prompt_{i}", placeholder="например: сделай проще")
            
            col_text_1, col_text_2 = st.columns(2)
            with col_text_1:
                if st.button(f"📝 Перегенерировать", key=f"btn_text_{i}"):
                    with st.spinner("Пишу текст..."):
                        try:
                            new_text = regenerate_text(slide, text_prompt)
                            slide["content"] = new_text
                            st.success("Обновлено!")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Ошибка: {e}")
            with col_text_2:
                if st.button(f"🔄 Откатить", key=f"btn_revert_text_{i}"):
                    slide["content"] = st.session_state.original_data["slides"][i].get("content", "")
                    st.success("Текст откачен!")
                    st.rerun()
            
            st.info(slide.get("content", "Нет текста"))
        
        st.divider()

    # --- ПЕРЕСБОРКА СТИЛЯ ---
    st.markdown("### 🎨 Пересобрать стиль")
    style_prompt = st.text_input("Пожелание к стилю:", placeholder="например: сделай светлее и теплее")
    
    col_style_1, col_style_2 = st.columns(2)
    with col_style_1:
        if st.button("Пересобрать стиль"):
            with st.spinner("Меняю оформление..."):
                try:
                    # Сохраняем текущий стиль перед изменением
                    if "previous_style" not in st.session_state:
                        st.session_state.previous_style = data.get("style", {})
                    
                    from presentation_agent import restyle_presentation
                    result = restyle_presentation(data, style_prompt, filename="restyled_presentation.pptx")
                    st.success("Стиль обновлён! Нажмите «Принять изменения и скачать», чтобы сохранить.")
                except Exception as e:
                    st.error(f"Ошибка: {e}")
    with col_style_2:
        if st.button("Вернуть предыдущий стиль"):
            if "previous_style" in st.session_state:
                data["style"] = st.session_state.previous_style
                st.success("Стиль возвращён!")
                st.rerun()
            else:
                st.warning("Нет сохранённого предыдущего стиля.")

    # --- ПРИНЯТЬ ИЗМЕНЕНИЯ ---
    st.markdown("### 💾 Принять изменения")
    if st.button("Принять изменения", type="primary"):
        with st.spinner("Собираю презентацию..."):
            try:
                with open("presentation_data.json", "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                
                style = data.get("style", {"background_color": "#ffffff", "text_color": "#000000", "font_name": "arial.ttf"})
                builder_agent(data, style, filename="final_presentation.pptx")
                
                st.session_state.pptx_ready = True
                st.success("✅ Изменения приняты! Теперь можно скачать презентацию.")
            except Exception as e:
                st.error(f"Ошибка сборки: {e}")

    # --- СКАЧАТЬ ПРЕЗЕНТАЦИЮ ---
    if st.session_state.get("pptx_ready"):
        with open("final_presentation.pptx", "rb") as file:
            st.download_button(
                label="📥 Скачать презентацию",
                data=file,
                file_name="presentation.pptx",
                mime="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                key="download_final_btn"
            )

    # --- НАЧАТЬ ЗАНОВО (С ПРЕДУПРЕЖДЕНИЕМ) ---
    st.markdown("### 🔄 Начать заново")
    if "confirm_reset" not in st.session_state:
        st.session_state.confirm_reset = False

    if not st.session_state.confirm_reset:
        if st.button("Начать заново"):
            st.session_state.confirm_reset = True
            st.rerun()
    else:
        st.warning("Вы уверены? Все изменения будут потеряны.")
        col_reset_1, col_reset_2 = st.columns(2)
        with col_reset_1:
            if st.button("Да, начать заново"):
                st.session_state.current_data = None
                st.session_state.original_data = None
                st.session_state.pptx_ready = False
                st.session_state.confirm_reset = False
                st.rerun()
        with col_reset_2:
            if st.button("Отмена"):
                st.session_state.confirm_reset = False
                st.rerun()