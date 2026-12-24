idf_component_register(SRCS "node.c" "wifi_setup.c" EMBED_TXTFILES "setup.html" "certs/isrg_root_x1.pem"
    "certs/manager_roots.pem"
    INCLUDE_DIRS "." REQUIRES
    nvs_flash esp_wifi esp_netif esp_event esp_http_server app_update
    esp_driver_rmt mbedtls esp_http_client esp-tls json esp_app_format esp_timer esp_driver_gpio esp_partition wpa_supplicant
    PRIV_REQUIRES spi_flash)
set(crate "${CMAKE_CURRENT_SOURCE_DIR}/..")
set(engine "${CMAKE_CURRENT_BINARY_DIR}/cargo/riscv32imc-unknown-none-elf/release/libphosphor.a")
add_custom_command(OUTPUT "${engine}" COMMAND cargo rustc -p phosphor-ffi --locked --release
    --manifest-path "${crate}/Cargo.toml" --target-dir "${CMAKE_CURRENT_BINARY_DIR}/cargo"
    --lib --crate-type staticlib --target riscv32imc-unknown-none-elf
    DEPENDS "${crate}/Cargo.toml" "${crate}/Cargo.lock" "${crate}/engine.rs"
            "${crate}/ffi/Cargo.toml" "${crate}/ffi/lib.rs" "${crate}/ffi/boot.rs"
            "${crate}/ffi/poll.rs" "${crate}/ffi/stand.rs" "${crate}/ffi/updates.rs"
            "${crate}/boot.rs" "${crate}/clock.rs" "${crate}/connectivity.rs" "${crate}/http.rs" "${crate}/playback.rs"
            "${crate}/poll.rs" "${crate}/provisioning.rs" "${crate}/reply.rs"
            "${crate}/stand.rs" "${crate}/updates.rs" "${crate}/usb_trial.rs" VERBATIM)
add_custom_target(show_engine DEPENDS "${engine}")
add_dependencies(${COMPONENT_LIB} show_engine)
target_link_libraries(${COMPONENT_LIB} PUBLIC "${engine}")

set(name_source "${CMAKE_CURRENT_SOURCE_DIR}/../../manager/stand_name.py")
set(name_header "${CMAKE_CURRENT_BINARY_DIR}/stand_words.h")
add_custom_command(OUTPUT "${name_header}" COMMAND "${PYTHON}" "${name_source}" "${name_header}"
    DEPENDS "${name_source}" VERBATIM)
target_sources(${COMPONENT_LIB} PRIVATE "${name_header}")
target_include_directories(${COMPONENT_LIB} PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
