from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool

from .. import takes
from ..config import Paths
from ..deps import get_paths

router = APIRouter()


@router.get("/takes")
async def list_takes(paths: Paths = Depends(get_paths)):
    return await run_in_threadpool(takes.list_takes, paths)
