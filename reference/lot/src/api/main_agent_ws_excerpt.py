    app.include_router(removed.router)

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket):
        if not auth.request_authenticated(db, ws.cookies):
            await ws.close(code=1008)
            return
        await ws_hub.connect(ws)
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            ws_hub.disconnect(ws)

    @app.websocket("/ws/agent/{device_id}")
    async def agent_websocket_endpoint(ws: WebSocket, device_id: str, token: str = "", model: str = "Android"):
        expected = db.get_setting("agent_token", "")
        if not expected or token != expected:
            await ws.close(code=1008)
            return
        client_ip = ws.client.host if ws.client else ""
        await agent_hub.register(device_id, ws, ip=client_ip, model=model)
        db.add_log(f"4.5G Telefon Ajanı bağlandı: {device_id} ({client_ip})", level="INFO")
        
        # Auto-register or match device in SQLite
        existing_devs = db.list_devices()
        dev_row = next((d for d in existing_devs if d.get("serial") == device_id or d.get("name") in (device_id, model)), None)
        if not dev_row:
            dev_row = db.create_device({
                "name": f"{model} (4.5G)",
                "serial": device_id,
                "usb_vid": "45G0",
                "usb_pid": "WSS0",
                "screen_width": 720,
                "screen_height": 1560,
                "profile_path": "profiles/galaxy_a11_mt5.json",
            })
        db.update_device_status(dev_row["id"], "ready", aoa_version=2)

        # Auto-create default MT5 account if none exists so orders can be routed
        accs = db.list_accounts()
        if not accs:
            db.create_account({
                "device_id": dev_row["id"],
                "label": "MT5 4.5G Canlı Hesap",
                "login": "ACG-46K",
                "server": "ACGMarkets-Server",
                "account_type": "Real",
                "balance": 46250.0,
                "max_lot": 5.0,
                "daily_max_orders": 20,
                "daily_max_loss": 925.0,
                "enabled": 1,
            })

        await ws_hub.broadcast("devices_changed", db.list_devices())
        await ws_hub.broadcast("system_state", system._build_state(app).model_dump())
        try:
            while True:
                payload = await ws.receive_json()
                agent_hub.handle_incoming(device_id, payload)
                if "battery" in payload and payload["battery"] is not None:
                    db.update_device_status(dev_row["id"], "ready", battery=int(payload["battery"]))
                    await ws_hub.broadcast("devices_changed", db.list_devices())
        except WebSocketDisconnect:
            agent_hub.unregister(device_id)
            db.update_device_status(dev_row["id"], "offline")
            db.add_log(f"4.5G Telefon Ajanı koptu: {device_id}", level="WARN")
            await ws_hub.broadcast("devices_changed", db.list_devices())
            await ws_hub.broadcast("system_state", system._build_state(app).model_dump())

    agent_dir = pathlib.Path(__file__).resolve().parents[2] / "agent"

    @app.get("/setup")
    @app.get("/setup_agent.sh")
    @app.get("/install.sh")
    async def serve_setup_script(request: Request):
        return RedirectResponse(url="/api/agent/install.sh", status_code=307)

    @app.get("/agent/phone_agent.py")
    async def serve_phone_agent():
