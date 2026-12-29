import os
import asyncio
import aiomysql

class Database:
    _pool = None

    @classmethod
    async def get_pool(cls):
        if cls._pool is None:
            cls._pool = await aiomysql.create_pool(
                host=str(os.getenv('DB_HOST')),
                port=3306,
                user=str(os.getenv('DB_USER')),
                password=str(os.getenv('DB_PASSWORD')),
                db=str(os.getenv('DB_BASE')),
                charset='utf8mb4',
                autocommit=True,
                minsize=5,
                maxsize=300,
                pool_recycle=300,
                connect_timeout=10,
                echo=False,
                cursorclass=aiomysql.DictCursor
            )
        return cls._pool
    
    @classmethod
    async def close(cls):
        try:
            if cls._pool is not None:
                if hasattr(cls._pool, '_close_waiter'):
                    cls._pool._close_waiter.cancel()
                
                cls._pool.close()
                
                try:
                    await asyncio.wait_for(cls._pool.wait_closed(), timeout=10.0)
                except:
                    pass

                cls._pool = None
        except:
            cls._pool = None
    
    @classmethod
    async def add(cls, info, base):
        pool = await cls.get_pool()

        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                columns = list([f'`{key}`' for key in info.keys()])
                values = list(info.values())

                columns_str = ', '.join(columns)
                values_str = ', '.join(['%s'] * len(values))

                await cur.execute(f'INSERT INTO {base} ({columns_str}) VALUES ({values_str})', values)
    
    @classmethod
    async def get(cls, info, base):
        pool = await cls.get_pool()

        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                columns = list([f'`{key}` = %s' for key in info.keys()])
                values = tuple(info.values())

                columns_str = ' AND '.join(columns)
                
                await cur.execute(f'SELECT * FROM {base} WHERE {columns_str}', values)
                result = await cur.fetchone()
                return result
    
    @classmethod
    async def set(cls, key, value, info):
        pool = await cls.get_pool()

        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                columns = list([f'`{key}` = %s' for key in info.keys()])
                values = tuple(info.values())

                columns_str = ' AND '.join(columns)
                
                await cur.execute(f'UPDATE users SET {key} = %s WHERE {columns_str}', (value,)+values)

    @classmethod
    async def execute(cls, query: str, params: tuple = ()):
        pool = await cls.get_pool()

        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(query, params)

    @classmethod
    async def executemany(cls, query: str, params: tuple = ()):
        pool = await cls.get_pool()

        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.executemany(query, params)

    @classmethod
    async def fetchall(self, query: str, params: tuple = ()):
        pool = await self.get_pool()

        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute(query, params)
                return await cur.fetchall()