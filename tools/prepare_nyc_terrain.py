"""Rebuild the compact display grid from a USGS 3DEP Float32 export."""
from pathlib import Path
from urllib.request import urlretrieve
import numpy as np
from ui.nyc_terrain import Terrain

URL = 'https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage?bbox=-74.03,40.675,-73.90,40.885&bboxSR=4326&imageSR=4326&size=1300,2100&format=tiff&pixelType=F32&f=image'

if __name__=='__main__':
    path = Path('build/manhattan-full.tif')
    path.parent.mkdir(exist_ok=True)
    if not path.exists():
        urlretrieve(URL,path)
    terrain = Terrain(path)
    assert terrain.z.shape == (2100,1300)
    np.savez_compressed('assets/nyc/manhattan-terrain.npz',origin=terrain.origin,step=terrain.step,
                        tenths=np.rint(terrain.z*10).astype('i2'))
