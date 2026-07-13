"""PlaSim postprocessing pipeline (postprocessor 2.0).

Converts raw PlaSim SRV output into netCDF files with the variables required
by the AI emulator (via the burn7 postprocessor and CDO), including vertical
interpolation to pressure levels, variable renaming/derivation, and optional
accumulation of precipitation variables.

Main entry point used by the experiment drivers (QDMC.sh / AI-DNS.sh):

    python3 postprocess_data.py --config MODEL_CONFIG.yaml \
        --input_file in1.nc[,in2.nc,...] --output_file out1.nc[,out2.nc,...] \
        [--use_multiprocessing]

See README.md in this directory for details and known limitations.
"""
import sys, os, shutil
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import subprocess
from os.path import join
from src.utils import YParams, submit_cdo_cmd
import argparse, re
import multiprocessing
from multiprocessing import Pool
from natsort import natsorted
from datetime import timedelta
import xarray as xr
import cftime
import numpy as np
from tqdm.auto import tqdm
import warnings
from netCDF4 import Dataset
import time
from random import randint
import json
import time

def rename_duplicate_files(lst):
    """Deduplicate file names in `lst` by appending _1, _2, ... before the extension."""
    count = {}
    new_list = []
    
    for item in lst:
        if item in count:
            count[item] += 1
            item_split = item.split('.')
            item_join = '.'.join(item_split[:-1])
            item_final = item_split[-1]
            new_list.append(f"{item_join}_{count[item]}.{item_final}")
        else:
            count[item] = 0
            new_list.append(item)
    
    return new_list

def try_command(cmd, output_file = None, max_tries = 3, wait_timer = 10, check_output = False):
    """Run a shell command with retries; optionally verify `output_file` was created."""
    command_completed = False
    num_tries = 0
    while not command_completed:
        if num_tries > max_tries:
            raise RuntimeError(f'Could not run command: {cmd}')
        try:
            if check_output:
                out = subprocess.run(cmd, shell=True, capture_output=True).stdout.decode()
            else:
                subprocess.run(cmd, shell=True)
            if output_file:
                assert os.path.isfile(output_file)
            command_completed = True
        except:
            print(f'Retrying command after {num_tries} tries: {cmd}')
            time.sleep(randint(5, wait_timer+5))
            num_tries += 1
    if check_output:
        return out

def parse_file_list(file_arg):
    """
    Parse a file argument that can be either a comma-separated string or a text file path.
    
    Parameters:
    ----------
    file_arg : str
        Either a comma-separated string of file paths, or a path to a text file
        containing one file path per line.
    
    Returns:
    -------
    list of str
        List of file paths, with whitespace stripped from each line.
    """
    if not file_arg:
        return []
    
    # Check if the argument is a file path that exists
    if os.path.isfile(file_arg):
        # Read lines from the file
        with open(file_arg, 'r') as f:
            file_list = [line.strip() for line in f.readlines() if line.strip()]
        return file_list
    else:
        # Treat as comma-separated string
        return [path.strip() for path in file_arg.split(',') if path.strip()]
            

def get_input_output_files(args, params):
    """
    Resolve and return a list of input files based on command-line arguments or configuration parameters.

    This function checks various sources for input files, including command-line arguments (`args`) 
    and configuration parameters (`params`). It ensures flexibility by accepting individual files, 
    directories, or a pre-defined list of files. If no valid input files are found, an error is raised.

    Parameters:
    ----------
    args : object
        Command-line arguments object, expected to have the attributes:
        - `input_file`: A single input file (string) or an empty list if not provided.
        - `input_dir`: A directory containing input files (string) or an empty string if not provided.
    
    params : object
        Configuration parameters object, optionally having the attributes:
        - `input_file`: A single input file (string).
        - `input_dir`: A directory containing input files (string).
        - `input_files`: A list of input files (list of strings).

    Returns:
    -------
    list of str
        A list of resolved input file paths.
    """
    # Initialize a flag to track if input files have been set
    input_files_set = False
    output_files_set = False

    # Check if the command-line argument 'input_files' is empty
    if len(args.input_files) == 0:
        # If 'input_file' is not provided, check if an 'input_dir' is specified
        if len(args.input_dir) > 0:
            # Collect all files in the specified directory and sort them naturally
            input_files = natsorted([join(args.input_dir, file) for file in os.listdir(args.input_dir)])
            input_files_set = True
        # If 'input_dir' is also not provided, check for a list of files in the params object
        elif hasattr(params, 'input_files'):
            if len(params.input_files) > 0:
                # Use the list of absolute file paths
                input_files = [os.path.abspath(file) for file in params.input_files]
                input_files_set = True
        # Check for a directory in the params object if file aren't specified
        elif hasattr(params, 'input_dir'):
            if len(params.input_dir) > 0:
                # Collect all files from the directory and sort them naturally
                input_files = natsorted([join(params.input_dir, file) for file in os.listdir(params.input_dir)])
                input_files_set = True
    else:
        # If 'input_files' is provided in the command-line arguments, parse it
        # (could be comma-separated string or path to text file)
        input_files = parse_file_list(args.input_files)
        input_files_set = True

    # Raise an error if no input files were found or specified
    if not input_files_set:
        raise ValueError('No input file(s) specified either in call or config file.')
    
    # Check if the command-line argument 'output_files' is empty
    if len(args.output_files) == 0:
        # If 'input_file' is not provided, check if an 'input_dir' is specified
        if len(args.save_dir) > 0:
            # Collect all files in the specified directory and sort them naturally
            output_files = [os.path.join(args.save_dir, '.'.join(os.path.basename(file).split('.')[:-1]) + '_postproc.nc') for file in input_files]
            if not (params.from_srv and hasattr(params, 'srv_filestr')):
                try:
                    assert len(output_files) == len(set(output_files))
                except:
                    raise ValueError('Input files contain repeat base file names. Please explicitly specify output file paths.')
            output_files_set = True
        # If 'save_dir' is also not provided, check for a list of files in the params object
        elif hasattr(params, 'output_files'):
            if len(params.output_files) > 0:
                # Use the list of absolute file paths
                output_files = [os.path.abspath(file) for file in params.output_files]
                output_files_set = True
        # Check for a directory in the params object if file aren't specified
        elif hasattr(params, 'save_dir'):
            if len(params.save_dir) > 0:
                # Collect all files from the directory and sort them naturally
                output_files = [os.path.join(params.save_dir, '.'.join(os.path.basename(file).split('.')[:-1]) + '_postproc.nc') for file in input_files]
                if not (params.from_srv and hasattr(params, 'srv_filestr')):
                    try:
                        assert len(output_files) == len(set(output_files))
                    except:
                        raise ValueError('Input files contain repeat base file names. Please explicitly specify output file paths.')
                output_files_set = True
    else:
        # If 'output_files' is provided in the command-line arguments, parse it
        # (could be comma-separated string or path to text file)
        output_files = parse_file_list(args.output_files)
        output_files_set = True
        
    # Raise an error if no output files were found or specified
    if not output_files_set:
        raise ValueError('No output file(s) specified either in call or config file.')
        
    try:
        assert len(input_files) == len(output_files)
    except:
        raise ValueError(f'Number of input files is {len(input_files)}, but number of output files is {len(output_files)}.')
    
    check_input_files = args.check_input_files
    if hasattr(params, 'check_input_files') and not check_input_files:
        check_input_files = params.check_input_files
    
    if check_input_files:
        len_input_files_total = len(input_files)
        if params.from_srv and hasattr(params, 'srv_filestr'):
            input_files, output_files = check_files(input_files, output_files, srv_filestr = params.srv_filestr)
        else:
            input_files, output_files = check_files(input_files, output_files)
        len_input_files = len(input_files)
        print(f'{len_input_files}/{len_input_files_total} will be processed.')

    # Return the resolved list of input files
    return input_files, output_files

def check_files(input_files, output_files, file_badness_fraction = 0.98, srv_filestr=None):
    """Filter out truncated/incomplete input files (smaller than a fraction of the mean size)."""
    if srv_filestr:
        good_input_files = [file for file in input_files if f'{srv_filestr}.' in os.path.basename(file)]
    else:
        good_input_files = input_files
    file_sizes = [os.path.getsize(file) for file in good_input_files]
    mean_file_size = np.mean(np.array(file_sizes))
    good_input_files_2 = [file for file, size in zip(good_input_files, file_sizes) if size > file_badness_fraction * mean_file_size]
    good_output_files = [file for file, infile in zip(output_files, input_files) if infile in good_input_files_2]
    return good_input_files_2, good_output_files

def get_file_year(file, ncdump_path):
    """Extract the year of the first timestamp of a netCDF file via ncdump."""
    cmd = [ncdump_path, '-sh', file]
    out = try_command(' '.join(cmd), check_output=True)
    match = re.search(r'(\d{4})-\d{2}-\d{2}', out)
    
    if match:
        return int(match.group(1))
    else:
        print("Year information not found in the NetCDF file.")
        return None
    
def convert_hPa_to_Pa(input_file, output_file, ncap2_path):
    """Convert the pressure-level coordinate from hPa to Pa using ncap2."""
    ncap2_cmd = [ncap2_path, '-O', '-s', '"plev=plev*100"', input_file, output_file]
    try_command(' '.join(ncap2_cmd), output_file=ncap2_cmd[-1])
    

def datetime_class_from_calendar(calendar):
    """
    Retrieve the appropriate datetime class corresponding to a given calendar type.

    This function maps calendar names to their corresponding `cftime` or `numpy` datetime classes. 
    It supports a variety of calendar systems commonly used in climate and geospatial data.

    Parameters:
    ----------
    calendar : str
        The name of the calendar type. Supported values include:
        - 'standard' or 'Gregorian': Standard Gregorian calendar.
        - 'noleap' or '365_day': Gregorian calendar without leap years.
        - 'proleptic_gregorian': Proleptic Gregorian calendar.
        - 'all_leap' or '366_day': Gregorian calendar with all years as leap years.
        - '360_day': Calendar with 360 days (12 months of 30 days each).
        - 'julian': Julian calendar.
        - 'datetime': Uses `numpy.datetime64` for standard datetime handling.

    Returns:
    -------
    type
    The datetime class corresponding to the specified calendar.
    """
    datetime_class_dict = {'standard': cftime.DatetimeGregorian,
                            'Gregorian:': cftime.DatetimeGregorian,
                            'noleap': cftime.DatetimeNoLeap,
                            '365_day': cftime.DatetimeNoLeap,
                            'proleptic_gregorian': cftime.DatetimeProlepticGregorian,
                            'all_leap': cftime.DatetimeAllLeap,
                            '366_day': cftime.DatetimeAllLeap,
                            '360_day': cftime.Datetime360Day,
                            'julian': cftime.DatetimeJulian,
                            'datetime': np.datetime64}
    return datetime_class_dict[calendar]

def infer_timedelta(file):
    """
    Infer the time duration (timedelta) of a dataset and categorize it as years, days, or hours.

    This function calculates the total time span of a dataset by examining the time variable in 
    a NetCDF file. The result is classified based on the magnitude of the duration.

    Parameters:
    ----------
    file : str
        Path to the NetCDF file containing the time variable.

    Returns:
    -------
    tuple
        A tuple containing:
        - `file_timedelta` (int or timedelta): The inferred time span of the dataset.
            - If the span is in years, this is an integer representing the number of years.
            - Otherwise, it's a `timedelta` object representing the duration in days or hours.
        - `timedelta_type` (str): The type of the timedelta, which can be one of:
            - 'years'
            - 'days'
            - 'hours'
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ds = xr.open_dataset(file, use_cftime=True)
    ds_timedelta = ds.time.values[-1] - ds.time.values[0] + (ds.time.values[1] - ds.time.values[0])
    if ds_timedelta.days >= 365:
        #print('Inferring timedelta in years...')
        file_timedelta = ds.time.values[-1].year - ds.time.values[0].year + 1
        timedelta_type = 'years'
    elif ds_timedelta.days >= 1:
        #print('Inferring timedelta in days...')
        file_timedelta = ds_timedelta
        timedelta_type = 'days'
    else:
        #print('Inferring timdelta in hours...')
        file_timedelta = ds_timedelta
        timedelta_type = 'hours'
    ds.close()
    return file_timedelta, timedelta_type

def get_file_start_end(start_date, timedelta_type, file_idx, file_timedelta, timedelta_hours):
    """
    Calculate the start and end dates for a file based on its time indexing and duration.

    This function computes the start and end dates of a file, accounting for the time delta type
    (years, days, or hours) and edge cases like February 29th in non-leap years.

    Parameters:
    ----------
    start_date : datetime.datetime
        The starting date of the dataset or time series.
    timedelta_type : str
        The type of the time delta, either 'years', 'days', or 'hours'.
    file_idx : int
        The index of the file in the sequence (e.g., file 0, file 1, etc.).
    file_timedelta : int or datetime.timedelta
        The duration covered by each file. For yearly deltas, this is an integer; for other types, 
        it is a `datetime.timedelta` object.
    timedelta_hours : int
        The number of hours to subtract from the end date for precise alignment.

    Returns:
    -------
    tuple
        A tuple containing:
        - `file_start_date` (datetime.datetime): The calculated start date of the file.
        - `file_end_date` (datetime.datetime): The calculated end date of the file.
    """
    if timedelta_type == 'years':
        try:
            file_start_date = start_date.replace(year=start_date.year + (file_idx * file_timedelta))
        except ValueError:
            # Handle February 29th case in a non-leap year
            file_start_date = start_date.replace(year=start_date.year + (file_idx * file_timedelta), day = 28)
        try:
            file_end_date = start_date.replace(year=start_date.year + ((file_idx + 1) * file_timedelta)) -\
                timedelta(hours = timedelta_hours)
        except ValueError:
            # Handle February 29th case in a non-leap year
            file_end_date = start_date.replace(year=start_date.year + ((file_idx + 1) * file_timedelta), day = 28) -\
                timedelta(hours = timedelta_hours)
    else:
        file_start_date = start_date + file_idx * file_timedelta
        file_end_date = start_date + (file_idx + 1) * file_timedelta - timedelta(hours = timedelta_hours)
    return file_start_date, file_end_date

def run_accumulate_precip(args):
    """
    Generate accumulated precipitation data using CDO (Climate Data Operators).

    This function processes precipitation rate data to compute accumulated precipitation over 
    specified time intervals (e.g., 6-hour or 24-hour periods) using CDO commands. It selects the 
    appropriate time ranges, applies time shifts, and outputs the accumulated precipitation to 
    temporary files.

    Parameters:
    ----------
    args : tuple
        A tuple containing the following arguments:
        - `output_file` (str): Path to the primary output file.
        - `output_file_m1` (str): Path to the preceding file in the sequence (m-1).
        - `output_file_p1` (str): Path to the succeeding file in the sequence (p+1).
        - `file_idx` (int): Index of the current file in the sequence.
        - `precip_rate_variables` (list of str): Variables representing precipitation rates 
          (e.g., 'pr', 'prl', 'prc').
        - `accum_precip_hours` (list of int): List of accumulation intervals in hours.
        - `file_timedelta` (int or timedelta): Duration of the file's time span.
        - `timedelta_type` (str): Type of time delta ('years', 'days', or 'hours').
        - `start_date` (datetime): The start date of the dataset or sequence.
        - `timedelta_hours` (int): Time resolution in hours.
        - `tmp_dir` (str): Path to a temporary directory for storing intermediate output files.

    Returns:
    -------
    list of str
        A list of paths to the generated accumulated precipitation output files.
    """
    output_file, output_file_m1, output_file_p1, file_idx, precip_rate_variables, accum_precip_hours, \
        file_timedelta, timedelta_type, start_date, timedelta_hours, tmp_dir, cdo_path = args

    cdo_cmd = [cdo_path, '-s', '-O']
    
    file_start_date, file_end_date = get_file_start_end(start_date, timedelta_type, file_idx, file_timedelta, timedelta_hours)

    if 'pr' in precip_rate_variables:
        accum_exprs = [[f"-expr,'pr_{accum_precip_hours_i}h=pr*3600*{accum_precip_hours_i}'", f"-runmean,{accum_precip_hours_i//timedelta_hours}"] \
                       for accum_precip_hours_i in accum_precip_hours]
    else:
        accum_exprs = [[f"-expr,'pr_{accum_precip_hours_i}h=(prl+prc)*3600*{accum_precip_hours_i}'", f"-runmean,{accum_precip_hours_i//timedelta_hours}"] \
                       for accum_precip_hours_i in accum_precip_hours]
    
    time_shifts = [(accum_precip_hours_i - timedelta_hours) * 60 // 2 for accum_precip_hours_i in accum_precip_hours]

    if output_file_m1 == output_file:
        if timedelta_type == 'years':
            m1_shift_cmd = [f'-shifttime,-{file_timedelta}years']
        elif timedelta_type == 'days':
            m1_shift_cmd = [f'-shifttime,-{file_timedelta.days}day']
        elif timedelta_type == 'hours':
            m1_shift_cmd = [f'-shifttime,-{file_timedelta.hours}hour']
    else:
        m1_shift_cmd = []
    
    if output_file_p1 == output_file:
        if timedelta_type == 'years':
            p1_shift_cmd = [f'-shifttime,{file_timedelta}years']
        elif timedelta_type == 'days':
            p1_shift_cmd = [f'-shifttime,{file_timedelta.days}day']
        elif timedelta_type == 'hours':
            p1_shift_cmd = [f'-shifttime,{file_timedelta.hours}hour']
    else:
        p1_shift_cmd = []

    cdo_cmd += [f'-seldate,{file_start_date.strftime("%Y-%m-%dT%H:%M:%S")},{file_end_date.strftime("%Y-%m-%dT%H:%M:%S")}']
    precip_output_files = [join(tmp_dir, os.path.basename(output_file).replace('.nc','') + f'_pr_{hours}h.nc') for hours in accum_precip_hours]

    for accum_expr, precip_output_file, time_shift in zip(accum_exprs, precip_output_files, time_shifts):
        cmd = cdo_cmd + [f'-shifttime,{time_shift}minute'] + accum_expr + ['-mergetime'] + \
            m1_shift_cmd + [output_file_m1, output_file] + p1_shift_cmd + [output_file_p1, precip_output_file]
        #print(' '.join(cmd))
        #subprocess.run(' '.join(cmd), shell=True)
        try_command(' '.join(cmd))

    return precip_output_files

def merge_and_save(args):
    """
    Merge and save geospatial data files, with options for variable selection and saving each variable individually.

    Parameters:
    ----------
    args : tuple
        A tuple containing the following arguments:
        - `output_file` (str): Path to the main output file containing merged data.
        - `save_dir` (str): Directory where output files will be saved.
        - `output_variables` (list of str): List of variables to extract and save (if specified).
        - `accum_precip_vars` (list of str): List of accumulated precipitation variable names to include.
        - `precip_files` (list of str): List of file paths containing accumulated precipitation data.
        - `save_each_var` (bool): Flag to indicate whether each variable should be saved in its own directory.

    Returns:
    -------
    str or None
        - Path to the final merged output file if `save_each_var` is `False`.
        - `None` if variables are saved individually (`save_each_var` is `True`).

    Raises:
    ------
    ValueError
        If `save_each_var` is `True` but no output variables are specified.
    """
    output_file_tmp, output_file, save_dir, output_variables, accum_precip_vars, precip_files, save_each_var, hPa_to_Pa, cdo_path, ncap2_path = args
    if not output_file:
        output_file = output_file_tmp
    if not output_variables and save_each_var:
        raise ValueError('No output variables specified, cannot save each variable individually.')
    if hPa_to_Pa:
        new_output_file_tmp = join(os.path.dirname(output_file_tmp), os.path.basename(output_file_tmp).replace('.nc', '_Pa.nc'))
        convert_hPa_to_Pa(output_file_tmp, new_output_file_tmp, ncap2_path)
        output_file_tmp = new_output_file_tmp
    if save_each_var:
        for var in output_variables:
            output_dir = join(save_dir, var)
            os.makedirs(output_dir, exist_ok=True)
            cdo_cmd = [cdo_path, '-s', '-O', f'-selname,{var}', output_file_tmp, os.path.join(output_dir, os.path.basename(output_file))]
            #submit_cdo_cmd(cdo_cmd)
            try_command(' '.join(cdo_cmd), output_file=cdo_cmd[-1])
        for accum_precip_var, precip_file in zip(accum_precip_vars, precip_files):
            output_dir = join(save_dir, accum_precip_var)
            os.makedirs(output_dir, exist_ok=True)
            cdo_cmd = [cdo_path, '-s', '-O', f'-selname,{accum_precip_var}', precip_file, os.path.join(output_dir, os.path.basename(output_file))]
            #submit_cdo_cmd(cdo_cmd)
            try_command(' '.join(cdo_cmd), output_file=cdo_cmd[-1])
        return None
    else:
        if output_file == output_file_tmp:
            final_output = join(save_dir, os.path.basename(output_file))
        else:
            final_output = output_file
        if len(accum_precip_vars) > 0:
            if output_variables:
                varsel = [f'-selname,{",".join(output_variables)}']
            else:
                varsel = []
            precip_sel = []
            for accum_precip_var, precip_file in zip(accum_precip_vars, precip_files):
                precip_sel += [f'-selname,{accum_precip_var}', precip_file]
            cdo_cmd = [cdo_path, '-s', '-O', '-merge'] + precip_sel + varsel + [output_file_tmp, final_output]
            #print(' '.join(cdo_cmd))
            #submit_cdo_cmd(cdo_cmd)
            try_command(' '.join(cdo_cmd), output_file=cdo_cmd[-1])
        else:
            os.rename(output_file_tmp, final_output)
        #print(f'Saved {join(save_dir, os.path.basename(output_file))}')
        return final_output

def try_makedirs(folder):
    """
    Safely create a directory if it does not already exist.

    Parameters:
    ----------
    folder : str
        Path to the directory to be created.
    """
    try:
        os.makedirs(folder, exist_ok=True)
    except:
        pass

def common_format_save(args):
    """
    Process, merge, and save meteorological data in a standardized format using Climate Data Operators (CDO).

    This function processes multiple input files containing meteorological data, optionally merging and converting 
    variables such as precipitation and temperature into a common format. The processed data is saved in a specified 
    directory with appropriate naming conventions. The function also handles variable name adjustments and spatial 
    coordinate changes as needed.

    Parameters:
    ----------
        args (tuple): A tuple of the following arguments:
            - output_files (list of str): List of input file paths to be merged and processed.
            - save_dir (str): Directory where the processed files will be saved.
            - output_variables (list of str): List of variable names to extract and save.
            - accum_precip_vars (list of str): Names of accumulated precipitation variables to process.
            - precip_files (list of list of str): Nested lists containing precipitation data file paths for each variable.
            - start_date (datetime): Start date of the processing period.
            - timedelta_hours (int): Number of hours to subtract from the end date.
            - tmp_dir (str): Temporary directory for intermediate file storage.
            - lat_name (str): Name of the latitude variable in the input files (if not 'lat').
            - lon_name (str): Name of the longitude variable in the input files (if not 'lon').
            - units (str): Either "Pa" or "hPa". If hPa, units are converted to Pa by multiplying by 100.
    """
    output_files, save_dir, output_variables, accum_precip_vars, precip_files, start_date, timedelta_hours, tmp_dir,\
        lat_name, lon_name, units, cdo_path, ncap2_path = args
    end_date = start_date.__class__(start_date.year + 1, 1, 1, 0, has_year_zero=start_date.has_year_zero) - \
        timedelta(hours = timedelta_hours)
    cdo_cmd = [cdo_path, '-s', '-O']
    merge_cmd = cdo_cmd +  [f'-seldate,{start_date.strftime("%Y-%m-%dT%H:%M:%S")},{end_date.strftime("%Y-%m-%dT%H:%M:%S")}']
    hPa_to_Pa = False
    if units == 'hPa':
        merge_cmd += ['-setattribute,plev@units="Pa"']
        hPa_to_Pa = True
    elif units != "Pa":
        raise ValueError('Units must either be hPa or Pa.')
    if lat_name != 'lat':
        merge_cmd += [f'-chname,{lat_name},lat']
    if lon_name != 'lon':
        merge_cmd += [f'-chname,{lon_name},lon']
    if len(output_files) > 1:
        merge_cmd += ['-mergetime']
    merge_cmd_out = merge_cmd.copy() + output_files
    if hPa_to_Pa:
        merged_file_hPa = join(tmp_dir, f'merged_{os.getpid()}_hPa.nc')
        merged_file = join(tmp_dir, f'merged_{os.getpid()}.nc')
        merge_cmd_out += [merged_file_hPa]
        #submit_cdo_cmd(merge_cmd_out)
        try_command(' '.join(merge_cmd_out), output_file=merge_cmd_out[-1])
        ncap2_cmd = [ncap2_path, '-O', '-s', '"plev=plev*100"', merged_file_hPa, merged_file]
        #submit_cdo_cmd(ncap2_cmd)
        try_command(' '.join(ncap2_cmd), output_file=ncap2_cmd[-1])
    else:
        merged_file = join(tmp_dir, f'merged_{os.getpid()}.nc')
        merge_cmd_out += [merged_file]
        #submit_cdo_cmd(merge_cmd_out)
        try_command(' '.join(merge_cmd_out), output_file=merge_cmd_out[-1])

    if len(precip_files) > 0:
        precip_merge_files = []
        for i, var in enumerate(accum_precip_vars):
            merge_cmd_precip = merge_cmd.copy()
            for precip_file in precip_files:
                merge_cmd_precip += [precip_file[i]]
            precip_merge_files.append(join(tmp_dir, f'merged_{var}_{os.getpid()}.nc'))
            merge_cmd_precip += [precip_merge_files[i]]
            #submit_cdo_cmd(merge_cmd_precip)
            try_command(' '.join(merge_cmd_precip), output_file=merge_cmd_precip[-1])
    #else:
    cdo_save_dir = save_dir
    if len(accum_precip_vars) > 0:
        for i, (merge_file, var) in enumerate(zip(precip_merge_files, accum_precip_vars)):
            try_makedirs(join(cdo_save_dir, var))
            varsel = [f'-selname,{var}']
            final_output = join(cdo_save_dir, var, f'{start_date.year}_gaussian.nc')
            cmd = cdo_cmd + varsel + [merge_file] + [final_output]
            #submit_cdo_cmd(cmd)
            try_command(' '.join(cmd), output_file=cmd[-1])
            #if lat_name != 'lat' or lon_name != 'lon':
            #    try_makedirs(join(save_dir, var))
            #    change_lat_lon_name(save_dir, var, tmp_dir, final_output, lat_name, lon_name)
    for var in output_variables:
        varsel = [f'-selname,{var}']
        if var == '2m_temperature':
            varsel = ['-chname,2m_temperature,tas'] + varsel
            save_var = 'tas'
        elif var == 'surface_pressure':
            varsel = ['-chname,surface_pressure,pl'] + varsel
            save_var = 'pl'
        else:
            save_var = var
        try_makedirs(join(cdo_save_dir, save_var))
        final_output = join(cdo_save_dir, save_var, f'{start_date.year}_gaussian.nc')
        cmd = cdo_cmd + varsel + [merged_file] + [final_output]
        #submit_cdo_cmd(cmd)
        try_command(' '.join(cmd), output_file=cmd[-1])
        #if lat_name != 'lat' or lon_name != 'lon':
        #    try_makedirs(join(save_dir, save_var))
        #    change_lat_lon_name(save_dir, save_var, tmp_dir, final_output, lat_name, lon_name)
    #print(f'Saved data for year {start_date.year}')
        
def check_postproc_file(file, variables):
    """
    Verify that a NetCDF file contains all the specified variables.

    This function checks if all the variable names in the provided list exist 
    in the given NetCDF file.

    Parameters:
    ----------
        file (str): Path to the NetCDF file to be checked.
        variables (list of str): List of variable names to verify in the file.

    Returns:
    -------
        bool: True if all specified variables are present in the file, 
              otherwise False.
    """
    nc_file = Dataset(file, mode="r")
    nc_variables = nc_file.variables.keys()
    #print(variables)
    #print(nc_variables)
    if all([variable in nc_variables for variable in variables]):
        return True
    else:
        return False
    
def get_precip_variables(params):
    """
    Identify precipitation-related variables from a set of surface variables.

    This function determines the precipitation rate variables and accumulated 
    precipitation variables based on the provided surface variables and a 
    precipitation pattern.

    Parameters:
    ----------
        params: An object containing the following attributes:
            - surface_variables (list of str): List of surface variable names to evaluate.
            - precip_pattern (str): A regular expression pattern to identify 
              accumulated precipitation variables.

    Returns:
    -------
        tuple:
            - precip_rate_variables (list of str): A list of precipitation rate 
              variables. If both 'prl' and 'prc' are present in `surface_variables`, 
              they are used; otherwise, ['pr'] is returned.
            - accum_precip_variables (list of str): A list of variables matching 
              the precipitation pattern from `surface_variables`.
    """
    if 'prl' in params.surface_variables and 'prc' in params.surface_variables:
        precip_rate_variables = ['prl', 'prc']
    else:
        precip_rate_variables = ['pr']
    accum_precip_variables = [surface_var for surface_var in params.surface_variables if re.fullmatch(params.precip_pattern, surface_var)]
    return precip_rate_variables, accum_precip_variables


def run_postprocessor(args):
    """
    Run the postprocessing pipeline on a given input file.

    This function initializes a `Postprocessor` object with the provided arguments,
    runs the postprocessing steps, and returns the path to the resulting output file.

    Parameters:
    ----------
        args (tuple): A tuple containing the following:
            - input_file (str): Path to the input file to be processed.
            - output_file (str): Path where the processed output file will be saved.
            - save_dir (str): Directory where intermediate and final outputs are stored.
            - params (object): A parameter object containing configurations required 
              for postprocessing.

    Returns:
    -------
        str: Path to the processed output file.
    """
    input_file, output_file, save_dir, params = args
    postprocessor = Postprocessor(input_file, output_file, save_dir, params)
    output_file = postprocessor.postprocess_data()
    return output_file

class Accumulator():
    """
    Handles the accumulation and processing of meteorological data from NetCDF files.

    The `Accumulator` class processes a series of output files by accumulating precipitation 
    data, optionally converting the data into a common format, and saving the results. 
    It is designed to handle precipitation rate and accumulation variables, while accommodating 
    various time formats (years, days, hours) and configurations.

    Parameters:
    ----------
        output_files (list of str): List of paths to the input NetCDF files.
        tmp_dir (str): Path to the temporary directory for intermediate files.
        save_dir (str): Path to the directory where final output files are saved.
        params (object): Configuration object with attributes for surface variables, time deltas, 
            calendar types, and precipitation-related settings.
        use_common_format (bool): Whether to save data in a common yearly format.
        save_each_var (bool): Whether to save each variable into its own file.
        pool (multiprocessing.Pool or None): Optional multiprocessing pool for parallel processing.
        datetime_class (class): Class for handling datetime objects, determined by the calendar type.
        timedelta_hours (int): Time step in hours for data processing, defaulting to 6 hours.
        file_timedelta (timedelta or int): Time duration for each file, inferred from configuration.
        timedelta_type (str): Unit of `file_timedelta` (e.g., 'years', 'days', 'hours').
        start_date (datetime): Start date of the first file in the dataset.
        precip_rate_variables (list of str): Names of precipitation rate variables.
        accum_precip_variables (list of str): Names of accumulated precipitation variables.
        accum_precip_hours (list of int): Accumulation periods for precipitation variables in hours.

    Methods:
    -------
        run_accumulate(): Processes the output files by accumulating precipitation, merging data, 
            and saving it in the desired format.
    """
    def __init__(self, output_files, output_files_tmp, save_dir, params, use_common_format=False, 
                 save_each_var=False, pool=None):
        # Initialize basic attributes
        self.output_files = output_files
        self.output_files_tmp = output_files_tmp
        self.save_dir = save_dir
        self.tmp_dir = os.path.dirname(output_files_tmp[0])
        self.params = params
        self.use_common_format = use_common_format
        self.save_each_var = save_each_var
        self.pool = pool
        
        # Determine datetime class based on calendar type
        self.datetime_class = cftime.DatetimeProlepticGregorian
        if hasattr(params, 'calendar'):
            self.datetime_class = datetime_class_from_calendar(params.calendar)
        
        # Determine time delta in hours
        if hasattr(params, 'timedelta_hours'):
            self.timedelta_hours = params.timedelta_hours
        else:
            Warning('No timedelta_hours specified, defaulting to 6 hours')
            self.timedelta_hours = 6

        # Determine file time spans for accumulation if needed
        if params.accumulate_precip or self.use_common_format:
            if hasattr(params, 'years_per_file'):
                self.file_timedelta = params.years_per_file
                self.timedelta_type = 'years'
            elif hasattr(params, 'days_per_file'):
                self.file_timedelta = timedelta(days=params.days_per_file)
                self.timedelta_type = 'days'
            elif hasattr(params, 'hours_per_file'):
                self.file_timedelta = timedelta(hours=params.hours_per_file)
                self.timedelta_type = 'hours'
            else:
                Warning('No file time span specified; inferring from the first output file...')
                self.file_timedelta, self.timedelta_type = infer_timedelta(output_files[0])
            # Extract start date from the first file
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                try:
                    ds = xr.open_dataset(output_files[0], use_cftime=True)
                except:
                    print('Trying tmp file...')
                    try:
                        ds = xr.open_dataset(output_files_tmp[0], use_cftime=True)
                    except:
                        raise ValueError(f'Could not open {output_files[0]} or {output_files_tmp[0]}')
            self.start_date = ds.time.values[0]
            ds.close()

        # Ensure common format is only used with compatible start dates
        if self.use_common_format:
            if self.start_date.month != 1 or self.start_date.day != 1 or self.start_date.hour != 0:
                Warning(f'Start date {self.start_date.strftime("%Y-%m-%dT%H:%M:%S")} is incompatible with common format. Disabling common format.')
                self.use_common_format = False

        # Process precipitation variables if required
        if params.accumulate_precip:
            self.precip_rate_variables, self.accum_precip_variables = get_precip_variables(self.params)
            self.accum_precip_hours = [int(var[3:-1]) for var in self.accum_precip_variables]

            # Validate accumulation hours
            for precip_var, hours in zip(self.accum_precip_variables, self.accum_precip_hours):
                if hours % self.timedelta_hours != 0:
                    raise ValueError(f'Accumulation time for "{precip_var}" ({hours} hours) is not divisible by the time delta ({self.timedelta_hours} hours).')
                elif self.timedelta_type in ['days', 'hours']:
                    if timedelta(hours=hours) > self.file_timedelta:
                        raise ValueError(f'Accumulation time ({hours} hours) exceeds file duration ({self.file_timedelta}).')
        else:
            self.accum_precip_variables = []
            self.accum_precip_hours = []

    def run_accumulate(self):
        """
        Perform accumulation and saving of data.

        This method handles the accumulation of precipitation variables, merges
        data files, and saves the processed outputs in the desired format.
        """
        os.makedirs(self.tmp_dir, exist_ok=True)

        # Determine variables to output
        output_variables = self.params.surface_variables + self.params.upper_air_variables
        if self.params.accumulate_precip:
            output_variables = list(set(output_variables) - set(self.accum_precip_variables))
            output_files_m1 = [self.output_files_tmp[0]] + self.output_files_tmp[:-1]
            output_files_p1 = self.output_files_tmp[1:] + [self.output_files_tmp[-1]]

            # Prepare inputs for precipitation accumulation
            precip_input = [
                (output_file, output_file_m1, output_file_p1, file_idx, 
                 self.precip_rate_variables, self.accum_precip_hours, self.file_timedelta, 
                 self.timedelta_type, self.start_date, self.timedelta_hours, self.tmp_dir, self.params.cdo_path) 
                for file_idx, (output_file, output_file_m1, output_file_p1) in 
                enumerate(zip(self.output_files_tmp, output_files_m1, output_files_p1))
            ]

            # Process precipitation accumulation with optional parallelism
            if self.pool:
                precip_output_files_all = list(tqdm(self.pool.imap(run_accumulate_precip, precip_input, chunksize=1), 
                                                    total=len(precip_input), 
                                                    desc="Accumulating precipitation"))
            else:
                precip_output_files_all = [
                    run_accumulate_precip(argv) for argv in tqdm(precip_input, desc="Accumulating precipitation")
                ]
        else:
            precip_output_files_all = [[] for _ in self.output_files]

        # Save results in common format or other formats as specified
        if self.use_common_format:
            # Logic for saving in common format
            if self.timedelta_type == 'years':
                if self.file_timedelta > 1:
                    if self.params.accumulate_precip:
                        year_output_files = [[self.output_files[i // self.file_timedelta]] for i in range(len(self.output_files) * self.file_timedelta)]
                    else:
                        year_output_files = [[self.output_files_tmp[i // self.file_timedelta]] for i in range(len(self.output_files) * self.file_timedelta)]
                    year_precip_files = [[precip_output_files_all[i // self.file_timedelta]] for i in range(len(precip_output_files_all) * self.file_timedelta)]
                    year_start_dates = []
                    for file in self.output_files:
                        file_start_year = get_file_year(file, self.params.ncdump_path)
                        for i in range(self.file_timedelta):
                            year_start_dates.append(self.datetime_class(file_start_year + i, 1, 1, 0, has_year_zero=self.start_date.has_year_zero))
                else:
                    if self.params.accumulate_precip:
                        year_output_files = [[file] for file in self.output_files]
                    else:
                        year_output_files = [[file] for file in self.output_files_tmp]
                    year_precip_files = precip_output_files_all
                    year_start_dates = [self.datetime_class(get_file_year(file[0], self.params.ncdump_path), 1, 1, 0, has_year_zero=self.start_date.has_year_zero) \
                                        for file in year_output_files]
            elif self.timedelta_type == 'days' or self.timedelta_type == 'hours':
                year_output_files = []
                year_precip_files = []
                year_start_dates = []
                files_used = 0
                year_start_date = self.start_date
                while files_used < len(self.output_files):
                    year_end_date = self.datetime_class(year_start_date.year + 1, 1, 1, 0, has_year_zero = self.start_date.has_year_zero)
                    if (year_end_date - year_start_date) % self.file_timedelta == timedelta(0):
                        files_in_year = (year_end_date - year_start_date) // self.file_timedelta
                        year_output_files.append(output_files[files_used:files_used+files_in_year])
                        year_precip_files.append(precip_output_files_all[files_used:files_used+files_in_year])
                        files_used += files_in_year
                    else:
                        files_in_year = np.ceil((year_end_date - year_start_date) / self.file_timedelta)
                        year_output_files.append(output_files[files_used:files_used+files_in_year])
                        year_precip_files.append(precip_output_files_all[files_used:files_used+files_in_year])
                        files_used += files_in_year - 1
                    year_start_dates.append(year_start_date)
                    year_start_date = year_end_date
            print(f'Test dataset: {year_output_files[0][0]}')
            test_ds = xr.open_dataset(year_output_files[0][0], use_cftime=True, engine = 'netcdf4')
            try:
                units = test_ds.plev.attrs['units']
            except:
                print('No plev units found, assuming units to be Pa.')
                units = 'Pa'
            save_args = [(output_files, save_dir, output_variables, self.accum_precip_variables, precip_files, start_date, 
                        self.timedelta_hours, self.tmp_dir, self.params.lat_name, self.params.lon_name, units, self.params.cdo_path,
                        self.params.ncap2_path)\
                        for output_files, precip_files, start_date in zip(year_output_files, year_precip_files, year_start_dates)]
            if self.pool:
                out = list(tqdm(self.pool.imap(common_format_save, save_args, chunksize=1), total = len(save_args), desc = 'Saving data to common format'))
            else:
                for argv in tqdm(save_args, desc = 'Saving data to common format'):
                    out = common_format_save(argv)

        else:
            # Logic for saving in default format
            hPa_to_Pa = False
            if self.params.plev_units == 'Pa' and self.params.interpolate:
                hPa_to_Pa = True
            save_args = [(output_file_tmp, output_file, save_dir, output_variables, self.accum_precip_variables, precip_files,
                          self.save_each_var, hPa_to_Pa, self.params.cdo_path, self.params.ncap2_path)\
                          for output_file_tmp, output_file, precip_files in zip(self.output_files_tmp, self.output_files, precip_output_files_all)]
            if self.pool:
                out = list(tqdm(self.pool.imap(merge_and_save, save_args, chunksize=1), total = len(save_args), desc = "Saving data"))
            else:
                for argv in tqdm(save_args, desc = "Saving data"):
                    out = merge_and_save(argv)



        
class Postprocessor():
    """
    Handles postprocessing of meteorological data, including data interpolation, accumulation of precipitation, 
    and geopotential height computation. This class is designed to process data using parameters provided by the user 
    and to integrate with external tools and scripts such as CDO and NCL.

    Attributes:
    ----------
        input_file (str): Path to the input NetCDF file.
        output_file (str): Path to the output NetCDF file.
        tmp_dir (str): Path to the temporary directory for intermediate files.
        params (object): Configuration object containing user-defined parameters for postprocessing.
        from_srv (bool): Whether the input file is from SRV (output from PlaSim model).
        compute_geopotential (bool): Whether to compute geopotential height during processing.
        interp_base_pressure_levels (list of float): Default pressure levels for interpolation.
        pressure_levels (list of float): Pressure levels to be used for interpolation, can be overridden by params.
        interpolate (bool): Whether to interpolate the data to pressure levels.
        sg_filepath (str): Path to the surface geopotential data file for geopotential height computation.
        ncl_script_path (str): Path to the NCL script for data interpolation.
        cdo_cmd (list of str): Base CDO command used for merging and other processing.
        accumulate_precip (bool): Whether to accumulate precipitation data.
        level_name (str): Name of the vertical level dimension in the dataset.
        surface_pressure_name (str): Name of the surface pressure variable in the dataset.
        lat_name (str): Name of the latitude variable in the dataset.
        lon_name (str): Name of the longitude variable in the dataset.
        non_interp_variables (list of str): Variables that do not require interpolation.
        non_interp_codes (list of int): Corresponding codes for the non-interpolated variables.
    
    Methods:
    -------
        create_burn7_namelist(): Generates a namelist file for pumaburner processing.
        run_burn(): Executes pumaburner to preprocess data when `from_srv` is True.
        run_interpolate(): Interpolates data to specified pressure levels using NCL.
        postprocess_data(): Orchestrates the postprocessing workflow, including interpolation, accumulation, 
                           and final file generation.
    """
    def __init__(self, input_file, output_file, tmp_dir, params):
        # Initialize basic attributes
        self.input_file = input_file
        self.output_file = output_file
        self.tmp_dir = tmp_dir
        self.params = params

        # Flags for special processing
        self.from_srv = False  # Whether input file is from SRV format
        self.compute_geopotential = False  # Whether to compute geopotential height

        # Default pressure levels for interpolation
        self.interp_base_pressure_levels = [50., 100., 150., 200., 250., 300., 400., 500.,
                                            600., 700., 850., 925., 1000.]
        self.pressure_levels = self.interp_base_pressure_levels.copy()
        self.interpolate = False

        # Paths for supporting files and scripts
        if hasattr(params, 'sg_filepath'):
            self.sg_filepath = params.sg_filepath
        else:
            self.sg_filepath = join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'boundary_data', 'sg.nc')
        if hasattr(params, 'ncl_script_path'):
            self.ncl_script_path = params.ncl_script_path
        else:
            self.ncl_script_path = join(os.path.dirname(os.path.abspath(__file__)), 'src', 'interpolate_data.ncl')
        
        # CDO base command for file manipulation
        self.cdo_cmd = [params.cdo_path, "-s", "-O"]

        # Initialize precipitation accumulation flag
        self.accumulate_precip = params.accumulate_precip

        # Set default variable names, with overrides from params if available
        self.level_name = params.level_name if hasattr(params, 'level_name') else 'lev'
        self.surface_pressure_name = params.surface_pressure_name if hasattr(params, 'surface_pressure_name') else 'pl'

        # Append grid file to CDO command if specified
        if hasattr(params, 'grid_file'):
            self.cdo_cmd += [f'-setgrid,{params.grid_file}']

        # Initialize latitude and longitude variable names
        self.lat_name = params.lat_name if hasattr(params, 'lat_name') else 'lat'
        self.lon_name = params.lon_name if hasattr(params, 'lon_name') else 'lon'

        # Initialize SRV-related processing
        if hasattr(params, 'from_srv'):
            self.from_srv = params.from_srv
        if self.from_srv:
            if not hasattr(params, 'pumaburner_script'):
                raise ValueError('from_srv is set to True, but pumaburner_script is not specified.')
            self.compute_geopotential = True
        elif hasattr(params, 'compute_geopotential'):
            self.compute_geopotential = params.compute_geopotential

        # Handle already computed geopotential height settings
        if not self.compute_geopotential and ('zg' in params.upper_air_variables or 'geopotential' in params.upper_air_variables):
            self.already_computed_zg_paxis = params.geopotential_paxis_name if hasattr(params, 'geopotential_paxis_name') else 'plev'

        # Override pressure levels if specified in params
        if hasattr(params, 'pressure_levels'):
            self.pressure_levels = params.pressure_levels

        # Check for interpolation flag
        if hasattr(params, 'interpolate'):
            self.interpolate = params.interpolate

        # Override surface geopotential file path if specified
        if hasattr(params, 'sg_filepath'):
            self.sg_filepath = params.sg_filepath

        # Override NCL script path if specified
        if hasattr(params, 'ncl_script_path'):
            self.ncl_script_path = params.ncl_script_path

        # Ensure prerequisites for interpolation
        if self.interpolate or self.compute_geopotential:
            if not hasattr(params, 'surface_pressure_name') and \
                    ('pl' not in self.params.surface_variables and 'ps' not in self.params.surface_variables):
                raise ValueError('interpolate is set to True, but neither pl nor ps are present in surface_variables.')
            
        # Initialize non-interpolated variables and codes
        self.non_interp_variables = []
        self.non_interp_codes = []
        for variable, code in zip(self.params.surface_variables, self.params.surface_codes):
            if params.accumulate_precip:
                if not re.fullmatch(self.params.precip_pattern, variable):
                    self.non_interp_variables.append(variable)
                    self.non_interp_codes.append(code)
            else:
                self.non_interp_variables.append(variable)
                self.non_interp_codes.append(code)
        # If computing geopotential but not interpolating other variables, add upper air variables to non-interp variables
        if not self.interpolate and self.compute_geopotential:
            for variable, code in zip(self.params.upper_air_variables, self.params.upper_air_codes):
                if variable != 'zg' and variable != 'geopotential':
                    self.non_interp_variables.append(variable)
                    self.non_interp_codes.append(code)

        # Ensure precipitation variables are included
        if params.accumulate_precip:
            if ('prl' not in self.non_interp_variables or 'prc' not in self.non_interp_variables) and 'pr' not in self.non_interp_variables:
                self.non_interp_variables.append('pr')
                self.non_interp_codes.append(260)

                


    def create_burn7_namelist(self):
        """
        Creates a namelist file for pumaburner, which specifies the variables and levels to process.

        Returns:
            str: Path to the generated namelist file.
        """
        burn_nl_filepath = join(self.tmp_dir, f'burn_{os.getpid()}.nl')
        code_str = ','.join([str(code) for code in self.non_interp_codes]) + ',' + \
            ','.join([str(code) for code in self.params.upper_air_codes if code not in [156]])
        with open(burn_nl_filepath, 'w') as file:
            file.write('VTYPE = S,\n')
            file.write('HTYPE = Grid,\n')
            file.write('MODLEV = 10,9,8,7,6,5,4,3,2,1,0\n')
            file.write('MEAN=0,\n')
            file.write('NetCDF=1,\n')
            file.write(f'CODE={code_str}')
        return burn_nl_filepath
    
    def run_burn(self):
        """
        Executes pumaburner for preprocessing data when `from_srv` is True.

        Returns:
            str: Path to the processed output file.
        """
        burn_nl_filepath = self.create_burn7_namelist()
        interp_input_file = os.path.abspath(join(self.tmp_dir, f'pumaburner_out_{os.getpid()}.nc'))
        burn_cmd = ['source', os.path.abspath(self.params.pumaburner_script), os.path.abspath(burn_nl_filepath),
                    os.path.abspath(self.input_file), interp_input_file]
        burn_cmd = ' '.join(burn_cmd)
        #print(burn_cmd)
        #print('Postprocessing PlaSim model data with pumaburner...')
        #out = subprocess.check_output(burn_cmd, shell=True)
        out = try_command(burn_cmd, check_output=True, output_file=interp_input_file)
        #subprocess.run('sleep 5', shell=True)
        #shutil.copy(os.path.abspath(self.input_file), interp_input_file)
        #print('Postprocessed PlaSim model data with pumaburner!')
        return interp_input_file
    
    def run_interpolate(self, upper_air_variables = None):
        """
        Perform interpolation of upper-air variables to specified pressure levels.

        This method processes upper-air variables by interpolating them to pressure levels
        defined in the configuration. It generates an intermediate NetCDF file containing
        the interpolated data.

        Returns:
            str: Path to the generated interpolated NetCDF file.
        
        Raises:
            RuntimeError: If the subprocess running the interpolation command fails.
        """
        upper_air_variables_interp = self.params.upper_air_variables.copy() if isinstance(upper_air_variables, type(None)) else upper_air_variables
        already_computed_geopotential = None
        if not params.compute_geopotential:
            if 'zg' in self.params.upper_air_variables:
                upper_air_variables_interp.remove('zg')
                already_computed_geopotential = 'zg'
            elif 'geopotential' in self.params.upper_air_variables:
                upper_air_variables_interp.remove('geopotential')
                already_computed_geopotential = 'geopotential'              
        if len(self.pressure_levels) >= 13:
            pressure_levels_interp = sorted(self.pressure_levels)
        else:
            pressure_levels_interp = sorted(list(set([50.,  100.,  150.,  200.,  250.,  300.,  400.,  500.,
                600.,  700.,  850.,  925., 1000.] + self.pressure_levels)))
        interp_file = join(self.tmp_dir, f'interp_{os.getpid()}.nc')
        #print(f'Interpolating to pressure levels {", ".join([str(plev) for plev in pressure_levels_interp])}')

        if hasattr(params, 'log_ps'):
            compute_ps = params.log_ps
        else:
            if 'pl' in self.params.surface_variables:
                compute_ps = 'True'
            else:
                compute_ps = 'False'
        has_interpolated = False
        try_interpolate_counter = 0
        while not has_interpolated:
            if try_interpolate_counter > 3:
                raise RuntimeError(f'Could not interpolate {self.interp_input_file}')
            try:
                if already_computed_geopotential:
                    cmd = f'''{self.params.ncl_path} -Q 'path_data_sigma="{self.interp_input_file}"' 'path_data_pressure="{interp_file}"' 'path_sg="{self.sg_filepath}"' 'lev_p_in=(/{','.join([str(lev) for lev in pressure_levels_interp])}/)' 'variables=(/"{'","'.join(upper_air_variables_interp)}"/)' 'include_zg="{already_computed_geopotential}"' 'include_zg_paxis="{self.already_computed_zg_paxis}"' 'compute_ps="{compute_ps}"' 'level_name="{self.level_name}"' 'surface_pressure_name="{self.surface_pressure_name}"' 'lat_name="{self.lat_name}"' 'lon_name="{self.lon_name}"' {self.ncl_script_path} '''
                else:
                    cmd = f'''{self.params.ncl_path} -Q 'path_data_sigma="{self.interp_input_file}"' 'path_data_pressure="{interp_file}"' 'path_sg="{self.sg_filepath}"' 'lev_p_in=(/{','.join([str(lev) for lev in pressure_levels_interp])}/)' 'variables=(/"{'","'.join(upper_air_variables_interp)}"/)' 'compute_ps="{compute_ps}"' 'level_name="{self.level_name}"' 'surface_pressure_name="{self.surface_pressure_name}"' 'lat_name="{self.lat_name}"' 'lon_name="{self.lon_name}"' {self.ncl_script_path} '''
                #print("ncl command:")
                #print(cmd)
                #subprocess.run(cmd, shell=True)
                try_command(cmd, output_file=interp_file)
                #assert os.path.isfile(interp_file, )
                has_interpolated = True
            except:
                print(f'Failed to interpolate {self.interp_input_file}, retrying...')
                try_interpolate_counter += 1
        #print('Finished interpolating to pressure levels')
        return interp_file


    def postprocess_data(self):
        """
        Post-process data by performing interpolation, merging, and validation.

        This method handles the end-to-end post-processing workflow, including:
        - Running interpolation if enabled.
        - Merging interpolated variables with non-interpolated ones.
        - Validating the output file to ensure it contains all required variables.

        Returns:
            str: Path to the final processed output file.

        Raises:
            ValueError: If the output file is missing required variables after retries.
        """
        check_file = False
        check_file_count = 0
        check_file_max = 3
        while not check_file:
            os.makedirs(self.tmp_dir, exist_ok=True)
            if self.from_srv:
                self.interp_input_file = self.run_burn()
            else:
                self.interp_input_file = self.input_file

            if self.params.interpolate or self.compute_geopotential:
                # If interpolate is False, we only need to use run_interpolate to compute geopotential
                if not self.params.interpolate:
                    self.interp_file = self.run_interpolate(upper_air_variables=["zg"])
                else:
                    self.interp_file = self.run_interpolate()
                combine_cmd = self.cdo_cmd + ["-merge", "-chname,lev_p,plev", f"-sellevel,{','.join([str(lev) for lev in self.pressure_levels])}", self.interp_file]
                combine_cmd += [f"-selname,{','.join(self.non_interp_variables)}", self.interp_input_file, self.output_file]
                #submit_cdo_cmd(combine_cmd)
                #print('combine_cmd:')
                #print(' '.join(combine_cmd))
                try_command(' '.join(combine_cmd), output_file=combine_cmd[-1])
            else:
                os.rename(self.interp_input_file, self.output_file)
            output_variables = self.params.surface_variables + self.params.upper_air_variables
            if self.params.accumulate_precip:
                precip_rate_variables, accum_precip_variables = get_precip_variables(self.params)
                output_variables = list(set(output_variables) - set(accum_precip_variables) | set(precip_rate_variables))
            check_file = check_postproc_file(self.output_file, output_variables)
            #check_file=True
            if not check_file:
                print(f'{os.path.basename(self.output_file)} is missing variables, retrying...')
                check_file_count += 1
                if check_file_count >= check_file_max:
                    raise ValueError(f'{os.path.basename(self.output_file)} could not be postprocessed.')
        #shutil.rmtree(self.tmp_dir)
        #"""
        return self.output_file


if __name__ == "__main__":
    """
    Main function for post-processing climate or meteorological data.

    This script handles input and output file configurations, data processing, and optional multiprocessing
    for efficiency. It supports features like accumulating precipitation data, saving in common formats,
    and saving variables individually. The workflow includes temporary directory management, parameter parsing,
    and invoking post-processing functions.

    Command-line arguments:
    -----------------------
    --config (str): Path to the YAML configuration file (default: 'config/test_lucie.yaml').
    --output_file (str): Path to the output file (default: '').
    --input_file (str): Path to the input file (default: '').
    --input_dir (str): Path to the input directory (default: '').
    --save_dir (str): Directory where results will be saved (default: '').
    --use_common_format (bool): Save data in a common format if specified (default: False).
    --use_multiprocessing (bool): Enable multiprocessing for post-processing (default: False).
    --save_each_var (bool): Save each variable in separate files (default: False).
    --overwrite (bool): Allow overwriting existing data in the save directory (default: True).
    --pressure_levels (str): Specify pressure levels as a comma-separated string (default: '').

    Key steps in the workflow:
    --------------------------
    1. Parse command-line arguments and configuration file.
    2. Set up the save directory and validate configurations.
    3. Retrieve input files and prepare temporary processing directories.
    4. Post-process data using either multiprocessing or sequential processing.
    5. Handle precipitation accumulation based on configuration or defaults.
    6. Save processed data, optionally in a common format or separate files per variable.
    7. Clean up temporary directories upon completion.

    Notes:
    ------
    - Requires a YAML configuration file specifying additional parameters like surface variables.
    - The script dynamically determines the precipitation accumulation method based on configuration.
    - Handles large data efficiently using optional multiprocessing.
    """

    start_time = time.time()
    # Parse command-line arguments for configuration and file options
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default='config/test_lucie_full.yaml', type=str)  # YAML config file path
    parser.add_argument("--input_files", default='', type=str)  # Comma-separated string containing input file paths
    parser.add_argument("--output_files", default='', type=str)  # Comma-separated string containing output file paths
    parser.add_argument("--input_dir", default='', type=str)  # Input directory path
    parser.add_argument("--save_dir", default='', type=str)  # Directory to save results
    parser.add_argument("--use_common_format", action='store_true')  # Flag to save in common format
    parser.add_argument("--use_multiprocessing", action='store_true')  # Enable multiprocessing
    parser.add_argument("--multiprocessing_cpus", default=16, type=int)
    parser.add_argument("--save_each_var", action='store_true')  # Save each variable separately
    parser.add_argument("--overwrite", action='store_true')  # Allow overwriting data
    parser.add_argument("--pressure_levels", default='', type=str)  # Comma-separated pressure levels
    parser.add_argument("--check_input_files", default=False, action='store_true')
    parser.add_argument("--delete_input", default = False, action='store_true')
    parser.add_argument("--variable_json", default="", type=str)
    parser.set_defaults(use_common_format=False, use_multiprocessing=False, overwrite=True, save_each_var=False)

    args = parser.parse_args()
    #multiprocessing.set_start_method('forkserver') 

    # Load parameters from the YAML configuration file
    params = YParams(args.config, 'postprocess', print_params=True)
    
    for arg, value in vars(args).items():
        print(f"{arg}: {value}")
        
    if args.multiprocessing_cpus < 2:
        args['use_multiprocessing'] = False

    # Determine the save directory, prioritizing command-line input
    save_dir = args.save_dir
    if len(save_dir) == 0:
        if hasattr(params, 'save_dir'):
            save_dir = params.save_dir
        else:
            raise ValueError('save_dir not specified in command line input or config file.')
        
    variable_json = args.variable_json
    if len(variable_json) == 0:
        variable_json = params.variable_json
    with open(variable_json, "r") as f:
        variable_data = json.load(f)
        
    if hasattr(params, "land_variables"):
        params['surface_variables'] = params['surface_variables'] + params['land_variables']
    if hasattr(params, "ocean_variables"):
        params['surface_variables'] = params['surface_variables'] + params['ocean_variables']
    #if hasattr(params, "diagnostic_variables"):
    #    params['surface_variables'] = params['surface_variables'] + params['diagnostic_variables']
    params['upper_air_codes'] = [variable_data[var]["code"] if var in variable_data else 0 for var in params.upper_air_variables]
    params['surface_codes'] = [variable_data[var]["code"] if var in variable_data else 0 for var in params.surface_variables]
    

    # Parse and update pressure levels from command-line arguments
    if len(args.pressure_levels) > 0:
        params['pressure_levels'] = [float(lev) for lev in args.pressure_levels.split(',')]

    # Retrieve the list of input files based on configurations
    input_files, output_files = get_input_output_files(args, params)

    # Set up a temporary directory for processing
    tmp_dir = join(save_dir, f'tmp_{os.getpid()}')
    output_files_tmp = [os.path.join(tmp_dir, filename) for filename in rename_duplicate_files([os.path.basename(file) for file in output_files])]

    # Ensure the temporary directory exists or handle overwriting conditions
    if not os.path.isdir(tmp_dir):
        os.makedirs(tmp_dir)
    else:
        if args.overwrite:
            print(f'Overwriting data in {tmp_dir}')
            os.makedirs(tmp_dir, exist_ok=True)
        else:
            raise ValueError(f'{tmp_dir} already exists and overwrite is set to False.')

    # Define precipitation variable pattern and determine accumulation strategy
    precip_pattern = r"pr_\d+h"
    accumulate_precip = False
    if any([re.fullmatch(precip_pattern, surface_var) for surface_var in params.surface_variables]):
        if hasattr(params, "accumulate_precip"):
            accumulate_precip = params.accumulate_precip
        elif hasattr(params, 'from_srv'):
            if params.from_srv:
                Warning('accumulate_precip is not specified in the config file. Will attempt to compute from precipitation rate after postprocessing.')
                accumulate_precip = True
        else:
            Warning('accumulate_precip is not specified in the config file. Assuming that accumulated precip has already been computed.')
            accumulate_precip = False
    params['accumulate_precip'] = accumulate_precip
    params['precip_pattern'] = precip_pattern

    # Set default latitude and longitude variable names if not specified
    if not hasattr(params, 'lat_name'):
        params['lat_name'] = 'lat'
    if not hasattr(params, 'lon_name'):
        params['lon_name'] = 'lon'

    # Prepare input data for processing, associating each file with parameters
    pool_input = [(input_file, output_file, os.path.join(tmp_dir, str(i)), params) for i, (input_file, output_file) in enumerate(zip(input_files, output_files_tmp))]

    # Process data with or without multiprocessing
    if args.use_multiprocessing:
        print(f'CPU count: {multiprocessing.cpu_count()}')
        pool = Pool(min(args.multiprocessing_cpus, multiprocessing.cpu_count()))  # Use a pool of workers
        out = list(tqdm(pool.imap(run_postprocessor, pool_input, chunksize=1), total=len(pool_input), desc="Postprocessing data", miniters=1))
    else:
        pool = None
        for argv in tqdm(pool_input, desc="Postprocessing data", miniters=1):
            run_postprocessor(argv)

    # Determine whether to save data in a common format or separate variables
    use_common_format = args.use_common_format
    if hasattr(params, 'use_common_format'):
        use_common_format = params.use_common_format

    save_each_var = args.save_each_var
    if hasattr(params, 'save_each_var'):
        save_each_var = params.save_each_var

    # Initialize and execute data accumulation and saving
    accumulator = Accumulator(output_files, output_files_tmp, save_dir, params, use_common_format, save_each_var, pool)
    accumulator.run_accumulate()
    
    if args.use_multiprocessing:
        pool.close()

    # Clean up temporary directories after processing
    shutil.rmtree(tmp_dir, ignore_errors=True)
    
    # Delete raw data after postprocessing
    if args.delete_input:
        for file in input_files:
            os.remove(file)

    end_time = time.time()
    elapsed_time = end_time - start_time
    print(f"Total postprocessing time: {elapsed_time} seconds")
