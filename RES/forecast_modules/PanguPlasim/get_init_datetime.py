"""Print the last timestamp of a netCDF file (used as forecast init datetime).

Usage: python get_init_datetime.py FILE.nc
"""
from xarray import open_dataset
import sys, warnings

if __name__ == "__main__":
    file = str(sys.argv[1:][0])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with open_dataset(file, engine = 'netcdf4') as ds:
            last_time = ds.time.values[-1]
            print(last_time.strftime("%Y-%m-%d %H:%M:%S"))
    
    