import os
import re
import pymupdf
import uuid
import aiohttp
import asyncio
import logging
from vkbottle import API
from pathlib import Path
from datetime import datetime
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from database import Database

class Downloader:
    def __init__(self):
        self.semaphore = asyncio.Semaphore(5)
        self.timeout = aiohttp.ClientTimeout(total=None, connect=10, sock_read=60)

        self.VK_GROUP_ID:int = -int(os.getenv('VK_GROUP_ID'))
        self.VK_GROUP_TOKEN:str = (os.getenv('VK_GROUP_TOKEN'))

        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s | %(levelname)-8s | %(name)s: %(message)s'
        )

    async def getAllPosts(self):
        try:
            api = API(self.VK_GROUP_TOKEN)
            posts = await api.wall.get(
                owner_id=self.VK_GROUP_ID,
                count=10,
                offset=0
            )

            async with aiohttp.ClientSession(timeout=self.timeout) as session:
                async with asyncio.TaskGroup() as tg:
                    for post in posts.items:
                        if post.attachments:
                            for attachment in post.attachments:
                                if attachment.type == 'doc':
                                    doc = attachment.doc
                                    if doc.ext == 'pdf':
                                        filename = f'{doc.title}'

                                        if not os.path.isfile(f'files/pdf/{filename}'):
                                            tg.create_task(
                                                self.downloadFile(session, doc.url, filename)
                                            )

        except Exception as e:
            logging.exception('Ошибка getAllPosts: %r', e)

    async def downloadFile(self, session, url, filename):
        if not os.path.exists('files/pdf'):
            os.mkdir('files/pdf')

        async with self.semaphore:
            async with session.get(url) as resp:
                resp.raise_for_status()
                data = await resp.read()

        await asyncio.to_thread(Path(f'files/pdf/{filename}').write_bytes, data)

        await self.pdfToPng(filename)

    async def renderPdf(self, filename):
        doc = pymupdf.open(f'files/pdf/{filename}')
        results = []

        def getGroups(rows):
            for row in rows:
                groups = rows[row]
                if 'ИЗМЕНЕНИЯ'.upper() not in [g.upper() for g in groups]:
                    if 'время' in groups:
                        groups.remove('время')

                    if '' in groups:
                        groups.remove('')
                    
                    if None in groups:
                        groups.remove(None)
                    
                    if len(groups) > 0:
                        groups = ''.join(groups)
                        groups = groups.replace('/', '').replace('-', '').upper()
                        return groups
        
        for num in range(doc.page_count):
            page = doc[num]
            words = page.get_text('words')
            rows = {}
            date = datetime.now()

            for word in words:
                y = round(word[3])
                if y not in rows:
                    rows[y] = []
                rows[y].append(word[4])

            group = getGroups(rows)
            id = self.get_uuid()
            filepath = f'files/png/{id}.png'
            

            if not os.path.isfile(filepath):
                page = doc.load_page(num)
                blocks = page.get_text('blocks')
                drawings = page.get_drawings()
                cords = {
                    'minx': page.rect.width,
                    'miny': page.rect.height,
                    'maxx': 0,
                    'maxy': 0
                }

                # minx
                for b in blocks:
                    cords['minx'] = min(cords['minx'], b[0])
                for d in drawings:
                    cords['minx'] = min(cords['minx'], d['rect'].x0)

                # miny
                for b in blocks:
                    cords['miny'] = min(cords['miny'], b[1])
                for d in drawings:
                    cords['miny'] = min(cords['miny'], d['rect'].y0)

                # maxx
                for b in blocks:
                    cords['maxx'] = max(cords['maxx'], b[2])
                for d in drawings:
                    cords['maxx'] = max(cords['maxx'], d['rect'].x1)

                # maxy
                for b in blocks:
                    cords['maxy'] = max(cords['maxy'], b[3])
                for d in drawings:
                    cords['maxy'] = max(cords['maxy'], d['rect'].y1)

                clip = pymupdf.Rect(cords['minx'], cords['miny'], cords['maxx'], cords['maxy'])
                dpi = 300 if page.rect.width > 700 else 700

                pix = page.get_pixmap(dpi=dpi, clip=clip, alpha=False)
                pix.save(filepath)
                results.append((group, id, date))

        return results

    async def pdfToPng(self, filename):

        if not os.path.exists('files/png'):
            os.mkdir('files/png')

        doc = pymupdf.open(f'files/pdf/{filename}')

        if doc.page_count == 0:
            return

        exists = await Database.fetchall('SELECT uuid FROM files WHERE id = %s', (filename,))

        if len(exists) < doc.page_count or not all(os.path.exists(f'files/png/{file['uuid']}.png') for file in exists):
            for file in exists:
                file = f'files/png/{file['uuid']}.png'
                if os.path.exists(file):
                    os.remove(file)

            await Database.execute('DELETE FROM files WHERE id = %s', (filename,))

            try:
                results = await self.renderPdf(filename)
                results = [(filename,) + result for result in results]

                await Database.executemany(
                    'INSERT INTO files (id, `group`, uuid, `date`) VALUES (%s, %s, %s, %s)',
                    results
                )
            except Exception as e:
                logging.exception(f'Ошибка executemany: {e}')
        
        else:
            exists = await Database.fetchall('SELECT uuid FROM files')
            exists = set([f'{f['uuid']}.png' for f in exists])
            files = set(os.listdir('files/png'))
            delete_files = files - exists

            for file in delete_files:
                os.remove(f'files/png/{file}')

    def get_uuid(self):
        for _ in range(100):
            id = str(uuid.uuid4())
            pattern = re.compile(rf"^{id}_\d+\.png$")
            matches = [p for p in Path("./files/png").iterdir() if p.is_file() and pattern.match(p.name)]

            if not matches:
                return id

    async def dayClear(self):
        if not os.path.exists('files/pdf'):
            os.mkdir('files/pdf')
        if not os.path.exists('files/png'):
            os.mkdir('files/png')

        for file in os.listdir('files/pdf'):
            os.remove(f'files/pdf/{file}')
        for file in os.listdir('files/png'):
            os.remove(f'files/png/{file}')

        await Database.execute('DELETE FROM files')
        await Database.execute('DELETE FROM notifications WHERE addDate < NOW() - INTERVAL 90 DAY')

        await asyncio.sleep(5)

        await self.getAllPosts()

    async def start(self):

        await Database.execute('''
            CREATE TABLE IF NOT EXISTS `files` (
            `id` text,
            `group` text,
            `uuid` varchar(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci,
            `date` DATETIME(3),
            PRIMARY KEY (`uuid`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
        ''')
        
        await Database.execute('''
            CREATE TABLE IF NOT EXISTS `notifications` (
            `id` bigint NOT NULL AUTO_INCREMENT,
            `filename` varchar(100) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci DEFAULT NULL,
            `bot` varchar(10) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci DEFAULT NULL,
            `status` tinyint(1) DEFAULT '0',
            `date` date DEFAULT (curdate()),
            PRIMARY KEY (`id`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
        ''')

        await Database.execute('''
            CREATE TABLE IF NOT EXISTS `users` (
            `id` bigint NOT NULL AUTO_INCREMENT,
            `user_id` bigint NOT NULL,
            `platform` varchar(10) NOT NULL,
            `userstate` int DEFAULT '0',
            `groupname` varchar(15) DEFAULT 'АА-000/0',
            PRIMARY KEY (`id`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
        ''')

        scheduler = AsyncIOScheduler()

        scheduler.add_job(self.getAllPosts, 'interval', minutes=2)
        scheduler.add_job(self.dayClear, 'cron', hour=0, minute=0)

        scheduler.start()

        logging.info('Планировщик запущен!')

        await self.getAllPosts()

        try:
            await asyncio.Event().wait()
        except Exception as e:
            logging.exception('Ошибка завершения: %r', e)
            await Database.close()
        

async def main():
    downloader = Downloader()

    await downloader.start()

if __name__ == '__main__':
    asyncio.run(main())