
def main():
    if not BOT_TOKEN:
        raise RuntimeError(
            "BOT_TOKEN is missing. Add it in Render Environment Variables."
        )

    # Render Web Service settings
    port = int(os.getenv("PORT", "10000"))
    render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    webhook_path = os.getenv("WEBHOOK_PATH", "abu-nawaf-hook").strip("/")
    webhook_secret = os.getenv("WEBHOOK_SECRET_TOKEN", "").strip()

    if not render_url:
        raise RuntimeError("RENDER_EXTERNAL_URL is missing.")

    if not webhook_secret:
        raise RuntimeError("WEBHOOK_SECRET_TOKEN is missing.")

    if len(webhook_secret) < 1 or len(webhook_secret) > 256:
        raise RuntimeError("Invalid WEBHOOK_SECRET_TOKEN length.")

    init_db()

    app = Application.builder().token(BOT_TOKEN).build()

    # Customer commands
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("cancel", cancel))

    # Admin commands
    app.add_handler(CommandHandler("admin", admin_command))
    app.add_handler(CommandHandler("orders", orders_command))
    app.add_handler(CommandHandler("count", count_command))

    # Buttons and customer messages
    app.add_handler(CallbackQueryHandler(callbacks))
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, collect_order)
    )

    webhook_url = f"{render_url}/{webhook_path}"

    logger.info("Starting Abu Nawaf Cattle Bot with Webhook")
    logger.info("Webhook server port: %s", port)

    app.run_webhook(
        listen="0.0.0.0",
        port=port,
        url_path=webhook_path,
        webhook_url=webhook_url,
        secret_token=webhook_secret,
        drop_pending_updates=True,
        allowed_updates=Update.ALL_TYPES,
    )


if __name__ == "__main__":
    main()
