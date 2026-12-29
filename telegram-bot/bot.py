import os
import asyncio
import textwrap
import aiogram
import logging
from database import Database
from datetime import datetime
from aiogram.enums import ParseMode
from aiogram import F
from aiogram.filters.command import Command
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove, InputMediaPhoto, InputMediaDocument, FSInputFile, CallbackQuery, Message, InputProfilePhotoStatic
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from aiogram.exceptions import TelegramRetryAfter

class Bot():
    def __init__(self):
        self.bot:aiogram.Bot = aiogram.Bot(token=os.getenv('TELEGRAM_BOT_TOKEN'))
        self.dp:aiogram.Dispatcher = aiogram.Dispatcher()
        self.router:aiogram.Router = aiogram.Router()

        scheduler = AsyncIOScheduler()
        scheduler.add_job(self.checkDate, 'interval', minutes=2)
        scheduler.add_job(self.changeProfilePhoto, 'interval', hours=6)

        self.keyboardMenu = ReplyKeyboardMarkup(keyboard=[
            [KeyboardButton(text='📆 Узнать расписание')],
            [KeyboardButton(text='🗂 Доступные файлы')]
        ], resize_keyboard=True)
        self.keyboardBack = ReplyKeyboardMarkup(keyboard=[
            [KeyboardButton(text='Назад')]
        ], resize_keyboard=True)
        self.keyboardNone = ReplyKeyboardRemove()

        self._register_handlers()
        scheduler.start()

        self.dp.include_router(self.router)

        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s | %(levelname)-8s | %(name)s: %(message)s'
        )

        self.month = None

    def _register_handlers(self):
        self.router.message.register(self.start_message, Command('start'))
        self.router.message.register(self.message, F.text)

    async def start_message(self, message:aiogram.types.Message):
        await message.answer('👋Добро пожаловать!\n\n❗️Это неофициальный бот для получения расписания КУиЭ.\n⚠️При использовании могут возникать некоторые ошибки, которые я стараюсь чинить.', reply_markup=self.keyboardMenu)

        info = await Database.get({'user_id':message.from_user.id,'platform':'telegram'}, 'users')
        if info is None:
            await Database.add({'user_id':message.from_user.id,'platform':'telegram'}, 'users')

    async def message(self, message:Message):

        text = message.text
        id = message.from_user.id
        
        info = await Database.get({'user_id':id,'platform':'telegram'}, 'users')
        if info is None:
            await Database.add({'user_id':id,'platform':'telegram'}, 'users')
            info = await Database.get({'user_id':id,'platform':'telegram'}, 'users')

        if text == 'Назад':
            await message.answer('Добро пожаловать в меню!', reply_markup=self.keyboardMenu)
            await Database.set('userstate', 0, {'user_id':id,'platform':'telegram'})
        elif info['userstate'] == 0:
            if 'Узнать расписание' in text:

                MGroup = ReplyKeyboardMarkup(keyboard=[
                    [KeyboardButton(text=info['groupname'])],
                    [KeyboardButton(text='Назад')]
                ], resize_keyboard=True)

                await message.answer(textwrap.dedent('''
                Введите вашу группу:
                Пример: АА-000
                (АА-000/0, если группа не одна).'''), reply_markup=MGroup)

                await Database.set('userstate', 1, {'user_id':id,'platform':'telegram'})
            elif 'Доступные файлы' in text:
                files = list(os.listdir('files/pdf'))

                if files is None or len(files) == 0:
                    await message.answer('Доступных файлов нет.', reply_markup=self.keyboardMenu)
                else:
                    text = '🗂 **Доступные файлы**\n\n'
                    text += '\n'.join([f'• {f}' for f in files])

                    await message.answer(text, reply_markup=self.keyboardMenu, parse_mode='Markdown')
        elif info['userstate'] == 1:
            await Database.set('userstate', 2, {'user_id':id,'platform':'telegram'})
            await Database.set('groupname', text.upper(), {'user_id':id,'platform':'telegram'})

            await message.answer('Загрузка файлов..', reply_markup=self.keyboardNone)
            await message.answer('Выберите файл:', reply_markup=await self.getFilesKeyboard())
        elif info['userstate'] == 2:
            await Database.set('userstate', 3, {'user_id':id,'platform':'telegram'})

            if not os.path.exists(f'files/pdf/{text}'):
                await Database.set('userstate', 2, {'user_id':id,'platform':'telegram'})
                await message.answer('Такого файла не существует! Выберите файл:', reply_markup=await self.getFilesKeyboard())
                return

            await message.answer('Загрузка расписания..', reply_markup=None)

            info = await Database.get({'user_id':id,'platform':'telegram'}, 'users')
            files = await self.checkGroup(info['groupname'], text)
            small_media = []
            big_media = []

            if files is None:
                await Database.set('userstate', 2, {'user_id':id,'platform':'telegram'})
                await message.answer('В этом файле нет вашей группы! Выберите файл:', reply_markup=await self.getFilesKeyboard())
                return

            if len(files) == 0:
                await Database.set('userstate', 2, {'user_id':id,'platform':'telegram'})
                await message.answer('Фотографии ещё не были обработаны. Пожалуйста, повторите попытку через одну минуту. Выберите файл:', reply_markup=await self.getFilesKeyboard())
                return
            
            for file in files:
                file = FSInputFile(f'files/png/{file}.png')
                if os.path.getsize(file.path) / (1024 * 1024) <= 10:
                    small_media.append(InputMediaPhoto(media=file))
                else:
                    big_media.append(InputMediaDocument(media=file))
            
            await Database.set('userstate', 0, {'user_id':id,'platform':'telegram'})

            await message.answer(f'Ваше расписание на <b>{text[:-4]}</b>:', reply_markup=self.keyboardMenu, parse_mode=ParseMode.HTML)

            if len(small_media) > 0:
                await message.answer_media_group(small_media)

            if len(big_media) > 0:
                await message.answer_media_group(big_media)

    async def getFilesKeyboard(self):
        files = list(os.listdir('files/pdf'))
        keyboardFiles = [[KeyboardButton(text='Назад')]] + [[KeyboardButton(text=i)] for i in files]

        return ReplyKeyboardMarkup(keyboard=keyboardFiles, resize_keyboard=True)

    async def checkGroup(self, groupname:str, filename:str):
        groupname = groupname.replace('/', '').replace('-', '')
        
        files = await Database.fetchall(f'SELECT uuid FROM files WHERE `group` LIKE %s AND id = %s ORDER BY date ASC', (f'%{groupname}%', filename))
        files = [f['uuid'] for f in files]

        for file in files:
            if not os.path.exists(f'files/png/{file}.png'):
                return []

        return files if len(files) > 0 else None

    async def checkDate(self):

        files = os.listdir('files/pdf')
        notifs = await Database.fetchall("SELECT * FROM notifications WHERE bot = 'tg'")
        notifs = [notif['filename'] for notif in notifs]

        await Database.executemany(
            'INSERT INTO notifications (filename, bot) VALUES (%s, %s)',
            [(file, 'tg') for file in files if file not in notifs]
        )

        notifs = await Database.fetchall("SELECT * FROM notifications WHERE bot = 'tg' AND status = 0")

        for notif in notifs:
            await Database.execute('UPDATE notifications SET status = 1 WHERE filename = %s', (notif['filename'],))

            await asyncio.create_task(self.sendAll(notif["filename"]))

    async def sendAll(self, text:str):
        users = await Database.fetchall('SELECT user_id FROM users WHERE platform = "telegram"')
        
        for user in users:
            user_id = user['user_id']

            for _ in range(3):
                try:

                    info = await Database.get({'user_id':user_id,'platform':'telegram'}, 'users')
        
                    files = await self.checkGroup(info['groupname'], text)
                    small_media = []
                    big_media = []
        
                    if files is None:
                        await Database.set('userstate', 2, {'user_id':user_id,'platform':'telegram'})
                        return await self.bot.send_message(user_id, f'В файле {text} нет вашей группы!')
        
                    if len(files) == 0:
                        await Database.set('userstate', 2, {'user_id':user_id,'platform':'telegram'})
                        return await self.bot.send_message(user_id, 'Фотографии ещё не были обработаны. Пожалуйста, повторите попытку через одну минуту. Выберите файл:', reply_markup=await self.getFilesKeyboard())
                    
                    for file in files:
                        file = FSInputFile(f'files/png/{file}.png')
                        if os.path.getsize(file.path) / (1024 * 1024) <= 10:
                            small_media.append(InputMediaPhoto(media=file))
                        else:
                            big_media.append(InputMediaDocument(media=file))
                    
                    await Database.set('userstate', 0, {'user_id':user_id,'platform':'telegram'})
        
                    await self.bot.send_message(user_id, f'Ваше расписание на <b>{text[:-4]}</b>:', reply_markup=self.keyboardMenu, parse_mode=ParseMode.HTML)

                    if len(small_media) > 0:
                        await self.bot.send_media_group(user_id, small_media)
        
                    if len(big_media) > 0:
                        await self.bot.send_media_group(user_id, big_media)

                    break
                    
                except TelegramRetryAfter as e:
                    await asyncio.sleep(e.retry_after)
                except Exception as e:
                    logging.error(f'Ошибка рассылки {user_id}: {e}')
                    await self.bot.send_message(user_id, 'Ошибка рассылки расписания.')
                    break
            
            await asyncio.sleep(0.05)


    async def changeProfilePhoto(self):

        current_month = datetime.now().month

        if current_month in (12, 1, 2):
            current_month = 'winter'
        elif current_month in (3, 4, 5):
            current_month = 'spring'
        elif current_month in (6, 7, 8):
            current_month = 'summer'
        else:
            current_month = 'autumn'

        if self.month == current_month:
            return

        self.month = current_month

        await self.bot.set_my_profile_photo(
            photo=InputProfilePhotoStatic(
                photo=FSInputFile(path=f'photos/{self.month}.jpg')
            ),
            request_timeout=120
        )

    async def start(self):
        logging.info('Телеграм-бот запущен!')

        await self.bot.delete_webhook(drop_pending_updates=True)

        await self.dp.start_polling(self.bot)

async def main():
    bot = Bot()

    try:
        await bot.start()
    except:
        await bot.session.close()
        await Database.close()

if __name__ == '__main__':
    asyncio.run(main())