/**
 * i18n.js — StayCovered translation strings.
 * All user-visible text must have both an "en" and an "es" entry.
 * Loaded before app.js.
 */

/* global window */
window.I18N = {
  en: {
    app_title: "StayCovered",
    app_subtitle: "Don't lose Medicaid over paperwork.",
    backup_mode: "backup mode",
    tab_chat: "Chat",
    tab_exempt: "Exemption Checker",
    tab_tracker: "Hours Tracker",
    chat_placeholder: "Ask a question about NY Medicaid work rules…",
    send_btn: "Send",
    chat_intro:
      "Chat explains what the sources say. It does not decide if you are exempt or if you have met the requirement. Use the Exemption Checker in this app and NY State of Health.",
    exempt_intro:
      "Answer a few questions to find out if you qualify for a work-rule exemption.",
    tracker_intro:
      "Log your community-engagement hours and download a calendar reminder.",
    loading: "Thinking…",
    error_generic: "Something went wrong. Please try again.",
    chat_relevance_notice: "This may not fully answer your question.",
    source_label: "Source",
    disclaimer:
      "Independent, open-source helper. Not affiliated with New York State or NY State of Health.",
    // Exemption checker
    exempt_btn_yes: "Yes",
    exempt_btn_no: "No",
    exempt_btn_not_sure: "I'm not sure",
    exempt_btn_start: "Check my exemption",
    exempt_btn_restart: "Start over",
    exempt_checking: "Checking…",
    exempt_result_title_exempt: "You may qualify for an exemption",
    exempt_result_title_not_exempt: "You may not qualify for an exemption",
    exempt_what_to_bring: "What to bring",
    exempt_sources: "Official sources",
    exempt_not_sure_note:
      "You answered \"I'm not sure\" for some questions. Please ask a navigator about those topics.",
    exempt_disclaimer_label: "Important",
    exempt_phone_label: "Call NY State of Health:",

    // Hours Tracker
    tracker_intro:
      "Track your hours and see if you meet the monthly requirement. Not legal advice.",
    hrs_add_entry: "Add Entry",
    hrs_date: "Date",
    hrs_hours: "Hours",
    hrs_type: "Type",
    hrs_type_work: "Work",
    hrs_type_volunteer: "Community Service (Volunteer)",
    hrs_type_job_training: "Job Training",
    hrs_notes: "Notes (optional)",
    hrs_save: "Save",
    hrs_cancel: "Cancel",
    hrs_edit: "Edit",
    hrs_delete: "Delete",
    hrs_confirm_delete: "Delete this entry?",
    hrs_no_entries: "No entries yet. Add one above.",
    hrs_this_month: "This month",
    hrs_of_80: "of 80 hours",
    hrs_met: "Requirement met",
    hrs_not_met: "Requirement not met",
    hrs_school_label: "I was enrolled in school at least half-time this month",
    hrs_school_yes: "Yes",
    hrs_school_no: "No",
    hrs_earnings_label: "Optional: earnings this month ($)",
    hrs_earnings_note:
      "If your earnings are at least $580 ($7.25 x 80 hours, the current federal minimum wage), that may also count. The state decides. Source: PL 119-21 §1902(xx)(2)(F), 139 Stat. 307.",
    hrs_met_school:
      "Met -- enrolled at least half-time. Source: PL 119-21 §1902(xx)(2)(D), 139 Stat. 307.",
    hrs_met_earnings:
      "Met -- earnings at or above $580 ($7.25 x 80 hours, federal minimum wage). The state decides. Source: PL 119-21 §1902(xx)(2)(F), 139 Stat. 307.",
    hrs_met_hours:
      "Met -- 80 or more hours logged. Source: PL 119-21 §1902(xx)(2)(A)-(E), 139 Stat. 307.",
    hrs_not_met_detail:
      "Not met. Need 80 hours of work, volunteer, or job training (or any mix), or be enrolled at least half-time, or earnings at or above $580. Source: PL 119-21 §1902(xx)(2)(A)-(F), 139 Stat. 307.",
    hrs_past_months: "Past months",
    hrs_no_past: "No past months recorded yet.",
    hrs_col_month: "Month",
    hrs_col_hours: "Hours",
    hrs_col_status: "Status",
    hrs_col_school: "School",
    hrs_col_earnings: "Earnings",
    hrs_download_csv_month: "Download CSV (this month)",
    hrs_download_csv_all: "Download CSV (all months)",
    hrs_download_print: "Download / Print this month",
    hrs_download_ics: "Download calendar reminder (.ics)",
    hrs_reminder_banner:
      "Today is on or after the 24th. Download or print this month's log before the month ends, and keep the paper. Later you may be able to photograph that paper or a paystub to restore your hours.",
    hrs_print_title: "StayCovered -- Hours Log",
    hrs_print_self_note:
      "This is my own record. StayCovered does not send this to New York State or NY State of Health.",
    hrs_not_legal: "Not legal advice.",
    hrs_cite_hours: "PL 119-21 §1902(xx)(2)(A)-(E), 139 Stat. 307",
    hrs_cite_school: "PL 119-21 §1902(xx)(2)(D), 139 Stat. 307",
    hrs_cite_earnings: "PL 119-21 §1902(xx)(2)(F), 139 Stat. 307",
    hrs_ics_summary: "Download or print your StayCovered hours log",
  },
  es: {
    app_title: "StayCovered",
    app_subtitle: "No pierdas Medicaid por papeleo.",
    backup_mode: "modo de respaldo",
    tab_chat: "Chat",
    tab_exempt: "Verificador de exención",
    tab_tracker: "Registro de horas",
    chat_placeholder: "Haz una pregunta sobre las reglas laborales de Medicaid en NY…",
    send_btn: "Enviar",
    chat_intro:
      "El chat explica lo que dicen las fuentes. No decide si usted califica para una exención o si ha cumplido el requisito. Use el Verificador de exención en esta aplicación y NY State of Health.",
    exempt_intro:
      "Responde unas preguntas para saber si calificas para una exención de las reglas laborales.",
    tracker_intro:
      "Registra tus horas de participación comunitaria y descarga un recordatorio de calendario.",
    loading: "Pensando…",
    error_generic: "Algo salió mal. Por favor, inténtalo de nuevo.",
    chat_relevance_notice: "Es posible que esto no responda completamente su pregunta.",
    source_label: "Fuente",
    disclaimer:
      "Herramienta independiente de código abierto. No está afiliada al Estado de Nueva York ni a NY State of Health.",
    // Verificador de exención
    exempt_btn_yes: "Sí",
    exempt_btn_no: "No",
    exempt_btn_not_sure: "No estoy seguro/a",
    exempt_btn_start: "Verificar mi exención",
    exempt_btn_restart: "Comenzar de nuevo",
    exempt_checking: "Verificando…",
    exempt_result_title_exempt: "Es posible que califique para una exención",
    exempt_result_title_not_exempt: "Es posible que no califique para una exención",
    exempt_what_to_bring: "Qué documentos llevar",
    exempt_sources: "Fuentes oficiales",
    exempt_not_sure_note:
      "Respondió \"no estoy seguro/a\" para algunas preguntas. Consulte a un asistente de inscripción (navigator) sobre esos temas.",
    exempt_disclaimer_label: "Importante",
    exempt_phone_label: "Llame a NY State of Health:",

    // Registro de horas
    tracker_intro:
      "Registra tus horas y verifica si cumples el requisito mensual. No es asesoramiento legal.",
    hrs_add_entry: "Agregar entrada",
    hrs_date: "Fecha",
    hrs_hours: "Horas",
    hrs_type: "Tipo",
    hrs_type_work: "Trabajo",
    hrs_type_volunteer: "Servicio comunitario (voluntario)",
    hrs_type_job_training: "Capacitación laboral",
    hrs_notes: "Notas (opcional)",
    hrs_save: "Guardar",
    hrs_cancel: "Cancelar",
    hrs_edit: "Editar",
    hrs_delete: "Eliminar",
    hrs_confirm_delete: "¿Eliminar esta entrada?",
    hrs_no_entries: "Aún no hay entradas. Agrega una arriba.",
    hrs_this_month: "Este mes",
    hrs_of_80: "de 80 horas",
    hrs_met: "Requisito cumplido",
    hrs_not_met: "Requisito no cumplido",
    hrs_school_label: "Estuve inscrito/a en la escuela al menos a mitad de tiempo este mes",
    hrs_school_yes: "Sí",
    hrs_school_no: "No",
    hrs_earnings_label: "Opcional: ingresos de este mes ($)",
    hrs_earnings_note:
      "Si tus ingresos son al menos $580 ($7.25 x 80 horas, el salario mínimo federal actual), eso también puede contar. El estado decide. Fuente: PL 119-21 §1902(xx)(2)(F), 139 Stat. 307.",
    hrs_met_school:
      "Cumplido -- inscrito/a al menos a mitad de tiempo. Fuente: PL 119-21 §1902(xx)(2)(D), 139 Stat. 307.",
    hrs_met_earnings:
      "Cumplido -- ingresos iguales o superiores a $580 ($7.25 x 80 horas, salario mínimo federal). El estado decide. Fuente: PL 119-21 §1902(xx)(2)(F), 139 Stat. 307.",
    hrs_met_hours:
      "Cumplido -- 80 horas o más registradas. Fuente: PL 119-21 §1902(xx)(2)(A)-(E), 139 Stat. 307.",
    hrs_not_met_detail:
      "No cumplido. Necesitas 80 horas de trabajo, voluntariado o capacitación (o cualquier combinación), o estar inscrito/a al menos a mitad de tiempo, o ingresos iguales o superiores a $580. Fuente: PL 119-21 §1902(xx)(2)(A)-(F), 139 Stat. 307.",
    hrs_past_months: "Meses anteriores",
    hrs_no_past: "Aún no hay meses anteriores registrados.",
    hrs_col_month: "Mes",
    hrs_col_hours: "Horas",
    hrs_col_status: "Estado",
    hrs_col_school: "Escuela",
    hrs_col_earnings: "Ingresos",
    hrs_download_csv_month: "Descargar CSV (este mes)",
    hrs_download_csv_all: "Descargar CSV (todos los meses)",
    hrs_download_print: "Descargar / Imprimir este mes",
    hrs_download_ics: "Descargar recordatorio de calendario (.ics)",
    hrs_reminder_banner:
      "Hoy es el día 24 o después. Descarga o imprime el registro de este mes antes de que termine, y guarda el papel. Más adelante podrías fotografiar ese papel o un talón de pago para restaurar tus horas.",
    hrs_print_title: "StayCovered -- Registro de horas",
    hrs_print_self_note:
      "Este es mi propio registro. StayCovered no lo envía al Estado de Nueva York ni a NY State of Health.",
    hrs_not_legal: "No es asesoramiento legal.",
    hrs_cite_hours: "PL 119-21 §1902(xx)(2)(A)-(E), 139 Stat. 307",
    hrs_cite_school: "PL 119-21 §1902(xx)(2)(D), 139 Stat. 307",
    hrs_cite_earnings: "PL 119-21 §1902(xx)(2)(F), 139 Stat. 307",
    hrs_ics_summary: "Descarga o imprime tu registro de horas de StayCovered",
  },
};
