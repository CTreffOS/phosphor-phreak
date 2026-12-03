idf_component_register(SRCS "node.c" "wifi_setup.c" EMBED_TXTFILES "setup.html" INCLUDE_DIRS "." REQUIRES
    nvs_flash esp_wifi esp_netif esp_event esp_http_server app_update
    esp_driver_rmt mbedtls esp_timer esp_driver_gpio)
set(engine "${CMAKE_CURRENT_BINARY_DIR}/libshow.a")
add_custom_command(OUTPUT "${engine}" COMMAND rustc --edition=2021 --crate-type=staticlib
    --target=riscv32imc-unknown-none-elf -C opt-level=s -C panic=abort
    "${CMAKE_CURRENT_SOURCE_DIR}/../engine.rs" -o "${engine}"
    DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/../engine.rs")
add_custom_target(show_engine DEPENDS "${engine}")
add_dependencies(${COMPONENT_LIB} show_engine)
target_link_libraries(${COMPONENT_LIB} PUBLIC "${engine}")
