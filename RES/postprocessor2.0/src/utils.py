#from geocat.comp.interpolation import interp_hybrid_to_pressure
import xarray as xr
import os, subprocess
import numpy as np
import matplotlib.pyplot as plt
import seaborn as sns
import cartopy.crs as ccrs
import cftime
import sys
import dask, warnings
dask.config.set(scheduler='synchronous')
dask.config.set(**{'array.slicing.split_large_chunks': True})





def sigma2pressure(path_data_raw, path_dst_interp, test=False, extrapolate=True):
    """
    Interpolates sigma levels to pressure levels for a given dataset and saves the result to a new file. 
    Args:
        path_data_raw (str): The path to the raw dataset file.
        path_sg (str): The path to the dataset containing the surface geopotential height.
        path_dst_interp (str): The path where the interpolated dataset will be saved.
        test (bool, optional): If True, only the first two time steps will be processed. Defaults to False.
        extrapolate (bool, optional): Whether to extrapolate values below ground. Defaults to True.

    Returns:
        dataset: The interpolated dataset.
    """
    print("==="*5 +  " Interpolating to pressure levels " + "==="*5)
    current_file = path_data_raw.split("/")[-1]
    print("Current file = " + current_file)
    current_file_interp = current_file.split(".")[0] + "_interp.nc"
    path_out = path_dst_interp + current_file_interp
    if os.path.exists(path_out):
        # path_out = f"{path_out[:-3]}_{date}.nc"
        os.remove(path_out) # not necessary (cause it will do it anyway) but safer I guess, for now. Maybe if something goes wrong after, it's a way to track that
        print("The file already exists. It will be overwritten.")
    print(f"The output file will be saved at: {path_out}")
    # if os.path.exists(path_out):
    #     # pass 
    #     print("The file already exists. It will be skipped.")
    #     continue

    # load data
    ds = xr.open_dataset(path_data_raw)
    if not ds.lev.attrs: # if the lev coordinate doesn't have attributes, we add them (needed for 'interp_hybrid_to_pressure'). Not present in inference data.
        print("Adding attributes to coordinates")
        ds['lev'].attrs['axis'] = 'Z'
        ds['lat'].attrs['axis'] = 'Y'
        ds['lon'].attrs['axis'] = 'X'
        ds.lev.attrs['positive'] = 'down' # this litle line cost me half a day of work. It's for guess_coord_axis to work properly.
        ds = ds.cf.guess_coord_axis()

    path_sg = "constant_masks/surface_geopotential.nc"
    sg = xr.open_dataarray(path_sg)
    # sg = sg['sg'].sel(time=sg.time[0]) 
    if test:
        ds = ds.isel(time=[0,1])
    # ds = ds.isel(time=[0,1])
    # change chank size
    ds = ds.chunk({"time": 100})
    # add zsfc to the dataset
    g = 9.80665
    ds['zsfc'] = sg / g

    #  Extract the desired variables (need numpy arrays for vertical interpolation)
    pl = ds["pl"]
    ps = np.exp(pl) # surface pressure (unit is Pa, must be for the vinth2p function)
    sigma = ds["lev"]
    lat = ds["lat"]
    lon = ds["lon"]

    # Compute the pressure levels from the sigma levels
    pres = ps * sigma
    # Save the pressure levels
    pres.attrs['long_name'] = 'pressure'
    pres.attrs['units'] = 'Pa'
    # Test / print the pressure levels
    start_date =  cftime.DatetimeProlepticGregorian(51, 1, 1, 0, 0, 0, 0, has_year_zero=True)
    print(pres.sel(time=start_date, lat=-51, lon=140, method='nearest').values/100)


    # Do the vertical interpolation
    # Define pressure levels
    plevs = np.array([50., 100., 150., 200., 250., 300., 400., 500., 600., 700., 850., 925., 1000.]) *100 # unit is Pa (must be hPa for the vinth2p function)
    plevs_da = xr.DataArray(plevs, dims='plev')
    plevs_da.attrs['units'] = 'Pa'
    plevs_da.attrs['long_name'] = 'Pressure levels'
    plevs_da.attrs['axis'] = 'Z'
    p0 = 1000 # unit is hPa (must be for the vinth2p function)



    # Create fake hyba array for the vinth2p function (defined for hybrid coordinates)
    fake = xr.zeros_like(sigma)


    # Interpolate to pressure levels and put it in a new dataset
    new_ds = ds.copy()
    # ds attrs 
    new_ds.attrs["history"] = "Created by PumaBurner 7.4, then interpolated to pressure levels using geocat"
    attrs = ds["ta"].attrs
    variables = ["ta", "ua", "va", "hus", "clw"]
    for var in variables:
        
        # var_p = vinth2p(ds[var], fake, sigma, plevs/100, ps, 1, p0, 1, extrapolate)
        if var == "ta":
            # geocat.comp.interpolation.interp_hybrid_to_pressure(data, ps, hyam, hybm, p0=100000.0, new_levels=array([100000., 92500., 85000., 70000., 50000., 40000., 30000., 25000., 20000., 15000., 10000., 7000., 5000., 3000., 2000., 1000., 700., 500., 300., 200., 100.], dtype=float32), lev_dim=None, method='linear', extrapolate=True, variable=None, t_bot=None, phi_sfc=None)
            var_p = interp_hybrid_to_pressure(ds[var], ps, fake, sigma, p0, plevs, method='linear', extrapolate=extrapolate, variable='temperature', t_bot=ds["tas"], phi_sfc=ds["zsfc"])
        else:
            var_p = interp_hybrid_to_pressure(ds[var], ps, fake, sigma, p0, plevs, method='linear', extrapolate=extrapolate, variable='other')

        var_p = xr.DataArray(var_p, dims=["time", "plev", "lat", "lon"], coords={"time": ds.time, "plev": plevs_da, "lat": ds.lat, "lon": ds.lon})
        var_p = var_p.astype(np.float32)
        var_p.attrs = ds[var].attrs
        new_ds[var] = var_p
    # delete the lev coordinate
    new_ds = new_ds.drop_vars("lev")
    # convert to dask array
    new_ds = new_ds.chunk({"time": 100})


    # new_ds.to_netcdf(path_out)
    # print("Saved file: ", path_out)
    return new_ds

def sigma2pressure_groundtruth(path_data_raw, current_file, interp_vars, path_dst_interp, time_range, test=False, extrapolate=True):
    """
    Interpolates sigma levels to pressure levels for a given dataset and saves the result to a new file. 
    Args:
        path_data_raw (str): The path to the raw dataset file.
        path_sg (str): The path to the dataset containing the surface geopotential height.
        path_dst_interp (str): The path where the interpolated dataset will be saved.
        test (bool, optional): If True, only the first two time steps will be processed. Defaults to False.
        extrapolate (bool, optional): Whether to extrapolate values below ground. Defaults to True.

    Returns:
        dataset: The interpolated dataset.
    """
    print("==="*5 +  " Interpolating to pressure levels " + "==="*5)
    #current_file = path_data_raw.split("/")[-1]
    print("Current file = " + current_file)
    current_file_interp = current_file.split(".")[0] + f"_interp.nc"
    path_out = os.path.join(path_dst_interp, current_file_interp)
    if os.path.exists(path_out):
        # path_out = f"{path_out[:-3]}_{date}.nc"
        os.remove(path_out) # not necessary (cause it will do it anyway) but safer I guess, for now. Maybe if something goes wrong after, it's a way to track that
        print("The file already exists. It will be overwritten.")
    print(f"The output file will be saved at: {path_out}")
    # if os.path.exists(path_out):
    #     # pass 
    #     print("The file already exists. It will be skipped.")
    #     continue

    raw_data_filepaths = [os.path.join(path_data_raw, var, current_file) for var in interp_vars + ['pl', 'tas']]
    # load data
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore",
                                message='^.*Unable to decode time axis into full numpy.datetime64 objects.*$')
        ds = xr.open_mfdataset(raw_data_filepaths, chunks = {'time': 10})
    ds['time'] = time_range

    if not ds.lev.attrs: # if the lev coordinate doesn't have attributes, we add them (needed for 'interp_hybrid_to_pressure'). Not present in inference data.
        print("Adding attributes to coordinates")
        ds['lev'].attrs['axis'] = 'Z'
        ds['lat'].attrs['axis'] = 'Y'
        ds['lon'].attrs['axis'] = 'X'
        ds.lev.attrs['positive'] = 'down' # this litle line cost me half a day of work. It's for guess_coord_axis to work properly.
        ds = ds.cf.guess_coord_axis()

    path_sg = "/path/to/work/PlaSim-emulator-diagnosis/Pangu-PlaSim-postprocessor/constant_masks/sg.nc"
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore",
                                message='^.*Unable to decode time axis into full numpy.datetime64 objects.*$')
        sg = xr.open_mfdataset(path_sg, parallel = True).sg
    # sg = sg['sg'].sel(time=sg.time[0]) 
    if test:
        ds = ds.isel(time=[0,1])
    # ds = ds.isel(time=[0,1])
    # change chank size
    ds = ds.chunk({"time": 10})
    # add zsfc to the dataset
    g = 9.80665
    ds['zsfc'] = sg / g

    #  Extract the desired variables (need numpy arrays for vertical interpolation)
    pl = ds["pl"]
    ps = np.exp(pl) # surface pressure (unit is Pa, must be for the vinth2p function)
    sigma = ds["lev"]
    lat = ds["lat"]
    lon = ds["lon"]

    # Compute the pressure levels from the sigma levels
    pres = ps * sigma
    # Save the pressure levels
    pres.attrs['long_name'] = 'pressure'
    pres.attrs['units'] = 'Pa'
    # Test / print the pressure levels
    #start_date =  cftime.DatetimeProlepticGregorian(51, 1, 1, 0, 0, 0, 0, has_year_zero=True)
    start_date = ds.time[0].item()
    print(pres.sel(time=start_date, lat=-51, lon=140, method='nearest').values/100)


    # Do the vertical interpolation
    # Define pressure levels
    plevs = np.array([50., 100., 150., 200., 250., 300., 400., 500., 600., 700., 850., 925., 1000.]) *100 # unit is Pa (must be hPa for the vinth2p function)
    plevs_da = xr.DataArray(plevs, dims='plev')
    plevs_da.attrs['units'] = 'Pa'
    plevs_da.attrs['long_name'] = 'Pressure levels'
    plevs_da.attrs['axis'] = 'Z'
    p0 = 1000 # unit is hPa (must be for the vinth2p function)



    # Create fake hyba array for the vinth2p function (defined for hybrid coordinates)
    fake = xr.zeros_like(sigma)


    # Interpolate to pressure levels and put it in a new dataset
    new_ds = ds.copy()
    # ds attrs 
    new_ds.attrs["history"] = "Created by PumaBurner 7.4, then interpolated to pressure levels using geocat"
    #attrs = ds["ta"].attrs
    #variables = ["ta", "ua", "va", "hus", "clw"]
    for var in interp_vars:
        
        # var_p = vinth2p(ds[var], fake, sigma, plevs/100, ps, 1, p0, 1, extrapolate)
        if var == "ta":
            # geocat.comp.interpolation.interp_hybrid_to_pressure(data, ps, hyam, hybm, p0=100000.0, new_levels=array([100000., 92500., 85000., 70000., 50000., 40000., 30000., 25000., 20000., 15000., 10000., 7000., 5000., 3000., 2000., 1000., 700., 500., 300., 200., 100.], dtype=float32), lev_dim=None, method='linear', extrapolate=True, variable=None, t_bot=None, phi_sfc=None)
            var_p = interp_hybrid_to_pressure(ds[var], ps, fake, sigma, p0, plevs, method='linear', extrapolate=extrapolate, variable='temperature', t_bot=ds["tas"], phi_sfc=ds["zsfc"])
        else:
            var_p = interp_hybrid_to_pressure(ds[var], ps, fake, sigma, p0, plevs, method='linear', extrapolate=extrapolate, variable='other')

        var_p = xr.DataArray(var_p, dims=["time", "plev", "lat", "lon"], coords={"time": ds.time, "plev": plevs_da, "lat": ds.lat, "lon": ds.lon})
        var_p = var_p.astype(np.float32)
        var_p.attrs = ds[var].attrs
        new_ds[var] = var_p
    # delete the lev coordinate
    new_ds = new_ds.drop_vars("lev")
    # convert to dask array
    new_ds = new_ds.chunk({"time": 10})


    # new_ds.to_netcdf(path_out)
    # print("Saved file: ", path_out)
    return new_ds

def sigma2pressure_fulldata(path_data_raw, current_file, interp_vars, path_dst_interp, time_range, test=False, extrapolate=True):
    """
    Interpolates sigma levels to pressure levels for a given dataset and saves the result to a new file. 
    Args:
        path_data_raw (str): The path to the raw dataset file.
        path_sg (str): The path to the dataset containing the surface geopotential height.
        path_dst_interp (str): The path where the interpolated dataset will be saved.
        test (bool, optional): If True, only the first two time steps will be processed. Defaults to False.
        extrapolate (bool, optional): Whether to extrapolate values below ground. Defaults to True.

    Returns:
        dataset: The interpolated dataset.
    """
    print("==="*5 +  " Interpolating to pressure levels " + "==="*5)
    #current_file = path_data_raw.split("/")[-1]
    print("Current file = " + current_file)
    current_file_interp = current_file.split(".")[0] + f"_interp.nc"
    path_out = os.path.join(path_dst_interp, current_file_interp)
    if os.path.exists(path_out):
        # path_out = f"{path_out[:-3]}_{date}.nc"
        os.remove(path_out) # not necessary (cause it will do it anyway) but safer I guess, for now. Maybe if something goes wrong after, it's a way to track that
        print("The file already exists. It will be overwritten.")
    print(f"The output file will be saved at: {path_out}")
    # if os.path.exists(path_out):
    #     # pass 
    #     print("The file already exists. It will be skipped.")
    #     continue

    # raw_data_filepaths = [os.path.join(path_data_raw, var, current_file) for var in interp_vars + ['pl', 'tas']]
    # load data
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore",
                                message='^.*Unable to decode time axis into full numpy.datetime64 objects.*$')
        ds = xr.open_mfdataset(os.path.join(path_data_raw, current_file))
    ds['time'] = time_range

    print('Lev attrs')
    print(ds['lev'].attrs)
    

    if not ds.lev.attrs: # if the lev coordinate doesn't have attributes, we add them (needed for 'interp_hybrid_to_pressure'). Not present in inference data.
        print("Adding attributes to coordinates")
        ds['lev'].attrs['axis'] = 'Z'
        ds['lat'].attrs['axis'] = 'Y'
        ds['lon'].attrs['axis'] = 'X'
        ds.lev.attrs['positive'] = 'down' # this litle line cost me half a day of work. It's for guess_coord_axis to work properly.
        ds = ds.cf.guess_coord_axis()

    path_sg = "/path/to/work/PlaSim-emulator-diagnosis/Pangu-PlaSim-postprocessor/constant_masks/sg.nc"
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore",
                                message='^.*Unable to decode time axis into full numpy.datetime64 objects.*$')
        sg = xr.open_mfdataset(path_sg, parallel = True).sg
    # sg = sg['sg'].sel(time=sg.time[0]) 
    if test:
        ds = ds.isel(time=[0,1])
    # ds = ds.isel(time=[0,1])
    # change chank size
    ds = ds.chunk({"time": 10})
    # add zsfc to the dataset
    g = 9.80665
    ds['zsfc'] = sg / g

    #  Extract the desired variables (need numpy arrays for vertical interpolation)
    pl = ds["pl"]
    ps = np.exp(pl) # surface pressure (unit is Pa, must be for the vinth2p function)
    sigma = ds["lev"]
    lat = ds["lat"]
    lon = ds["lon"]

    # Compute the pressure levels from the sigma levels
    pres = ps * sigma
    # Save the pressure levels
    pres.attrs['long_name'] = 'pressure'
    pres.attrs['units'] = 'Pa'
    # Test / print the pressure levels
    #start_date =  cftime.DatetimeProlepticGregorian(51, 1, 1, 0, 0, 0, 0, has_year_zero=True)
    start_date = ds.time[0].item()
    print(pres.sel(time=start_date, lat=-51, lon=140, method='nearest').values/100)


    # Do the vertical interpolation
    # Define pressure levels
    plevs = np.array([50., 100., 150., 200., 250., 300., 400., 500., 600., 700., 850., 925., 1000.]) *100 # unit is Pa (must be hPa for the vinth2p function)
    plevs_da = xr.DataArray(plevs, dims='plev')
    plevs_da.attrs['units'] = 'Pa'
    plevs_da.attrs['long_name'] = 'Pressure levels'
    plevs_da.attrs['axis'] = 'Z'
    p0 = 1000 # unit is hPa (must be for the vinth2p function)



    # Create fake hyba array for the vinth2p function (defined for hybrid coordinates)
    fake = xr.zeros_like(sigma)


    # Interpolate to pressure levels and put it in a new dataset
    new_ds = ds.copy()
    # ds attrs 
    new_ds.attrs["history"] = "Created by PumaBurner 7.4, then interpolated to pressure levels using geocat"
    #attrs = ds["ta"].attrs
    #variables = ["ta", "ua", "va", "hus", "clw"]
    for var in interp_vars:
        
        # var_p = vinth2p(ds[var], fake, sigma, plevs/100, ps, 1, p0, 1, extrapolate)
        if var == "ta":
            # geocat.comp.interpolation.interp_hybrid_to_pressure(data, ps, hyam, hybm, p0=100000.0, new_levels=array([100000., 92500., 85000., 70000., 50000., 40000., 30000., 25000., 20000., 15000., 10000., 7000., 5000., 3000., 2000., 1000., 700., 500., 300., 200., 100.], dtype=float32), lev_dim=None, method='linear', extrapolate=True, variable=None, t_bot=None, phi_sfc=None)
            var_p = interp_hybrid_to_pressure(ds[var], ps, fake, sigma, p0, plevs, method='linear', extrapolate=extrapolate, variable='temperature', t_bot=ds["tas"], phi_sfc=ds["zsfc"])
        else:
            var_p = interp_hybrid_to_pressure(ds[var], ps, fake, sigma, p0, plevs, method='linear', extrapolate=extrapolate, variable='other')

        var_p = xr.DataArray(var_p, dims=["time", "plev", "lat", "lon"], coords={"time": ds.time, "plev": plevs_da, "lat": ds.lat, "lon": ds.lon})
        var_p = var_p.astype(np.float32)
        var_p.attrs = ds[var].attrs
        new_ds[var] = var_p
    # delete the lev coordinate
    new_ds = new_ds.drop_vars("lev")
    for var in new_ds.variables:
        if var not in interp_vars + ['tas', 'pl', 'zsfc'] and var not in new_ds.coords:
            new_ds = new_ds.drop_vars(var)
    # convert to dask array
    new_ds = new_ds.chunk({"time": 10})



    # new_ds.to_netcdf(path_out)
    # print("Saved file: ", path_out)
    return new_ds



def compute_virtual_temperature(temp, specific_humidity):
    """
    Compute the virtual temperature from temperature and specific humidity.

    Parameters:
    temp (numeric): A multi-dimensional array of temperatures in K.
    specific_humidity (numeric): A multi-dimensional array of specific humidity (dimensionless).

    Returns:
    virtual_temp (numeric): A multi-dimensional array of virtual temperatures in K.
    """
    # Compute virtual temperature
    virtual_temp = temp * (1 + 0.61 * specific_humidity)
    return virtual_temp


def prepare_data_hydro(data_interp, path_data_raw, path_dst_prepa,  test=False):
    """
    Prepares data for further processing by interpolating to pressure levels, computing virtual temperature, and adding surface pressure and temperature.

    Parameters:
    path_data_interp (str): The path to the dataset that needs to be prepared. This data has been interpolated to pressure levels.
    path_sg (str): The path to the dataset containing the surface geopotential height.
    path_dst_prepa (str): The path where the prepared dataset will be saved.
    test (bool, optional): If True, only the first two time steps will be processed for testing purposes. Defaults to False.

    Returns:
    str: The path to the prepared dataset.
    """
    print("==="*5 +  " Preparing data for NCL function 'hydro' " + "==="*5)

    if '/' in path_data_raw:
        current_file = path_data_raw.split("/")[-1]
        current_file_prepa = current_file.split(".")[0] + "_interp_prepa.nc"
    else:
        current_file = path_data_raw
        current_file_prepa = current_file.split(".")[0] + "_interp_prepa.nc"
    print(current_file)
    path_out = os.path.join(path_dst_prepa, current_file_prepa)
    if os.path.exists(path_out):
    # path_out = f"{path_out[:-3]}_{date}.nc"
        os.remove(path_out) # not necessary (cause it will do it anyway) but safer I guess, for now. Maybe if something goes wrong after, it's a way to track that
        print("The file already exists. It will be overwritten.")
    print(f"The output file will be saved at: {path_out}")


    data = data_interp.copy()
    print('Opening sg file...')
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore",
                                message='^.*Unable to decode time axis into full numpy.datetime64 objects.*$')
        sg = xr.open_mfdataset("/path/to/work/PlaSim-emulator-diagnosis/Pangu-PlaSim-postprocessor/constant_masks/sg.nc", parallel = True).sg
    #print(sg)
    #print('Opened sg file')
    # sg doesn't have time dimension, we need to duplicate sg along the time dimension of data
    sg = sg.expand_dims(time=data.time)
 
    if test:
        data = data.sel(time=data.time[0:2])
        sg = sg.sel(time=sg.time[0:2])

    g = 9.80665
    new_data = data.copy()
    new_data['zsfc'] = sg / g
    new_data


    # create an array of ones with dimensions lon, lat, plevel
    pressure = xr.ones_like(new_data['ta'])
    # multiply the array by the pressure levels
    pressure = pressure * new_data.plev
    new_data["pressure"] = pressure

    # compute the virtual temperature
    tkv = compute_virtual_temperature(data['ta'], data['hus'])
    print('Computed virtual temperature')
    with dask.config.set(**{'array.slicing.split_large_chunks': True}):
        new_data['tkv'] = tkv
        new_data = new_data[['pressure', 'tkv', 'zsfc']]

        # for pressure and tkv, put the axis in the order plev, lat, lon, time
        new_data = new_data.transpose('plev', 'lat', 'lon', 'time')
        # add a new plev with the value 101325 just to indicate that this is surface pressure
        current_plev = new_data.plev.values
        updated_plev= np.append(current_plev, 101325)
        #print('Updated plev')
        #print(updated_plev)
        #print('new_data')
        #print(new_data)
        new_data = new_data.reindex(plev=updated_plev)

        # asign the value of the surface pressure to the new level
        new_data['pressure'][-1,] = np.exp(data['pl'].transpose('lat', 'lon', 'time'))
        # asign the value of the surface temperature tas to the new level
        new_data['tkv'][-1,] = data['tas'].transpose('lat', 'lon', 'time')
        # sort plev in descending order
        new_data = new_data.sortby('plev', ascending=False)
        # put plev as last dimension
        new_data = new_data.transpose('lat', 'lon', 'time', 'plev')
        #print(new_data)
        
        # save the new dataset
        new_data.to_netcdf(path_out)
        print("Saved file: ", path_out)
        return path_out
    
from ruamel.yaml import YAML
import logging

class YParams():
  """ Yaml file parser """
  def __init__(self, yaml_filename, config_name, print_params=False):
    self._yaml_filename = yaml_filename
    self._config_name = config_name
    self.params = {}

    if print_params:
      print("------------------ Configuration ------------------")

    with open(yaml_filename) as _file:

      for key, val in YAML().load(_file)[config_name].items():
        if print_params: print(key, val)
        if val =='None': val = None

        self.params[key] = val
        self.__setattr__(key, val)

    if print_params:
      print("---------------------------------------------------")

  def __getitem__(self, key):
    return self.params[key]

  def __setitem__(self, key, val):
    self.params[key] = val
    self.__setattr__(key, val)

  def __contains__(self, key):
    return (key in self.params)

  def update_params(self, config):
    for key, val in config.items():
      self.params[key] = val
      self.__setattr__(key, val)

  def log(self):
    logging.info("------------------ Configuration ------------------")
    logging.info("Configuration file: "+str(self._yaml_filename))
    logging.info("Configuration name: "+str(self._config_name))
    for key, val in self.params.items():
        logging.info(str(key) + ' ' + str(val))
    logging.info("---------------------------------------------------")

def submit_cdo_cmd(cmd):
    out = str(subprocess.check_output(' '.join(cmd), shell = True))[2:-1]
    if out != '':
        cmd.remove('-s')
        out = str(subprocess.check_output(' '.join(cmd), shell = True))[2:-1]
        raise ValueError(str(out))
