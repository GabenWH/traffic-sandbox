"""Track-relative heights in feet. Vertical transitions are modeled estimates."""
import numpy as np

STRUCTURE_HEIGHT={'Subway':-30.,'Elevated':24.,'Viaduct':24.,'Embankment':15.,
                  'Open Cut':-8.,'At Grade':0.}


def profile(points,offsets,heights):
    """Add grade breaks between surveyed structure classes, preserving XY alignment."""
    xy=np.asarray(points,dtype=float)
    along=np.r_[0.,np.cumsum(np.linalg.norm(np.diff(xy,axis=0),axis=1))]
    keys=[0.];levels=[heights[0]]
    for a,b,h,k in zip(offsets,offsets[1:],heights,heights[1:]):
        if h==k or b<=a:continue
        mid=(a+b)/2
        half=min((b-a)/2,abs(h-k)/.08)
        keys.extend([mid-half,mid+half]);levels.extend([h,k])
    keys.append(along[-1]);levels.append(heights[-1])
    samples=np.unique(np.r_[along,keys])
    return np.column_stack([np.interp(samples,along,xy[:,0]),np.interp(samples,along,xy[:,1]),
                            np.interp(samples,keys,levels)]).tolist()


def way_height(tags):
    try: layer=float(tags.get('layer',0))
    except ValueError:layer=0.
    if tags.get('tunnel','no') not in ('no','false','0'):return -30*max(1,abs(layer))
    if tags.get('bridge','no') not in ('no','false','0'):return 24*max(1,abs(layer))
    return 0.
