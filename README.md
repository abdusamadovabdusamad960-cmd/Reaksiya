# @reakksiya_Bot

## O'rnatish
1. ZIP ni oching, fayllarni GitHub'da yangi **Private** repoga yuklang.
2. Railway: New Project → Deploy from GitHub repo.
3. Variables: BOT_TOKEN (BotFather'dan), OWNER_ID=8975803698, OWNER_USERNAME=sheyxoga, DB_PATH=/data/bot.db
4. Servisga Volume qo'shing, mount path: /data (bo'lmasa har deployda ma'lumotlar o'chadi).
5. Deploy. Replica soni 1 bo'lsin.

Tokenni hech qachon GitHub'ga yozmang.

## Ko'p reaksiya
Bitta bot bitta postga faqat 1 ta reaksiya bosadi. 24 ta uchun 1 asosiy + 23 yordamchi bot kerak:
BotFather'da yarating → /admin → Yordamchi qo'shish → har birini kanalga admin qiling.
BotFather bitta akkauntga odatda 20 ta (Premium: 40) bot beradi. Kanalda adminlar 50 tagacha.

## Ishlatish
- Post oxiriga `/24` — buyruq o'chadi, reaksiyalar bosiladi.
- Yoki alohida `/24` xabari (reply yoki oxirgi post uchun).
- `/auto 10` — yangi postlarga avtomatik.
