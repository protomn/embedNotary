# embedNotary as header only ESP-IDF component

idf_component_register(
    INCLUDE_DIRS "../../../include"
    REQUIRES esp_timer freertos
)

target_compile_features(${COMPONENT_LIB} INTERFACE cxx_std_23)
