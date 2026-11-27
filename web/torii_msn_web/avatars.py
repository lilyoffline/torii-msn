"""Torii avatars as Messenger display pictures, for WLM 8.5 and newer.

Those versions fetch their own display picture from the storage service at sign-in (Escargot's GetProfile serves
storage/dp/<u>/<uu>/<uuid>.<ext> and <uuid>_thumb.<ext>) and then hand it to contacts as usual. We put the Torii
avatar there, and keep its hash: a picture they set in Messenger replaces our files, and we leave theirs alone.
MSN 7.x doesn't use the storage service; the account page offers the picture as a download for those.
"""
import hashlib
import io
from pathlib import Path
from typing import Any, Dict, Optional

STORAGE = Path('/data/storage/dp')
SIZES = { '': 96, '_thumb': 48 }


def storage_dir(uuid: str) -> Path:
	# As Escargot's _get_storage_path.
	return STORAGE / uuid[0:1] / uuid[0:2]


def current_hash(uuid: str) -> Optional[str]:
	"""Hash of the stored full-size picture, or None when there's none."""
	directory = storage_dir(uuid)
	if not directory.is_dir():
		return None
	for f in directory.iterdir():
		if f.stem == uuid:
			return hashlib.sha256(f.read_bytes()).hexdigest()
	return None


def is_ours_or_empty(link: Dict[str, Any]) -> bool:
	have = current_hash(link['msn_uuid'])
	return have is None or have == link.get('dp_hash')


def render(data: bytes) -> Dict[str, bytes]:
	"""The avatar as Messenger's pictures: square, 96x96 and a 48x48 thumbnail, PNG."""
	from PIL import Image
	img = Image.open(io.BytesIO(data))
	img.seek(0)
	img = img.convert('RGBA')
	side = min(img.size)
	left, top = (img.width - side) // 2, (img.height - side) // 2
	img = img.crop((left, top, left + side, top + side))
	out = {}
	for suffix, size in SIZES.items():
		buf = io.BytesIO()
		img.resize((size, size), Image.LANCZOS).save(buf, 'PNG')
		out[suffix] = buf.getvalue()
	return out


def store(uuid: str, pictures: Dict[str, bytes]) -> str:
	"""Writes our pictures (removing any other format's files); returns the full-size one's hash."""
	directory = storage_dir(uuid)
	directory.mkdir(parents = True, exist_ok = True)
	for f in directory.iterdir():
		if f.stem in (uuid, uuid + '_thumb') and f.suffix != '.png':
			f.unlink()
	for suffix, data in pictures.items():
		tmp = directory / '{}{}.png.tmp'.format(uuid, suffix)
		tmp.write_bytes(data)
		tmp.replace(directory / '{}{}.png'.format(uuid, suffix))
	return hashlib.sha256(pictures['']).hexdigest()
