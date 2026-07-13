; @author: Alexander Wikner
; @date: 2024-11-21
;*********************************************
; Vertically interpolate model data on sigma levels to pressure levels. Compute zg afterwards if requested.
;*********************************************  
begin
;*************************************************
; read in data
;*************************************************
; CHANGE THE PATH TO YOUR DATA FILE
; Argument to pass to function:
;   - path_data_sigma: path to data file containing atmospheric data on sigma levels and surface pressure (ps)
;   - path_data_pressure: path to output data file
;   - path_sg: path to data file containing surface geopotential (sg)
;   - lev_p_in: list of pressure levels from top to bottom
;   - variables: list of variables to interpolate
;   - include_zg: optional gepotential variable for if already-computed geopotential should be included in output file
;   - include_zg_paxis: name of plev axis if including optional already-computed geopotential
;   - compute_ps: optional boolean value for if surface pressure should be computed from log(surface pressure). Defaults to False.
;   - level_name: optional name of the variable for the sigma levels in the input file. Defaults to 'lev'
;   - surface_pressure_name: optional name of the variable denoting either the surface pressure or log(surface pressure).
;                            Defaults to "pl" if compute_ps = True or "ps" if compute_ps = False.
;   - lat_name: optional name for latitude coordinate. Defaults to "lat"
;   - lon_name: optional name for longitude coordinate. Defaults to "lon"
; year: int
; print("=============== Vertically interpolating data =================")
; path_data_sigma = tostring(path_data_sigma)
; path_data_pressure = tostring(path_data_pressure)
; path_sg = tostring(path_sg)
; print("path_data_prepa = " + path_data_sigma)
; print("path_data_pressure = " + path_data_pressure)
; print("path_sg = " + path_sg)

  if (isdefined("include_zg")) then
    include_ac_zg = True
    include_zg_name = tostring(include_zg)
    ;print(include_zg_name)
    if (isdefined("include_zg_paxis")) then
      include_zg_paxis = tostring(include_zg_paxis)
    else
      print("Already-computed zg is set to be included, but no plev axis name is specified.")
      exit()
    end if
  else
    ; Default value if the argument is not provided
    include_ac_zg = False
  end if

  ; Check if the command-line argument 'compute_ps' is provided
  if (isdefined("compute_ps")) then
    ; Convert the string to a boolean value
    if (compute_ps .eq. "True" .or. compute_ps .eq. "true") then
      compute_ps_bool = True
    elseif (compute_ps .eq. "False" .or. compute_ps .eq. "false") then
      compute_ps_bool = False
    else
      print("Invalid value for 'compute_ps'. Expected 'True' or 'False'.")
      exit()
    end if
  else
    ; Default value if the argument is not provided
    compute_ps_bool = False
  end if

  ; Check if the command-line argument 'level_name' is provided
  if (isdefined("level_name")) then
    ; Set value as string
    level_name = tostring(level_name)
  else
    ; Default value if the argument is not provided
    level_name = "lev"
  end if

  ; Check if the command-line argument 'surface_pressure_name' is provided
  if (isdefined("surface_pressure_name")) then
    ; Set value as string
    surface_pressure_name = tostring(surface_pressure_name)
  else
    ; Default value if the argument is not provided
    if (compute_ps_bool) then
      surface_pressure_name = "pl"
    else
      surface_pressure_name = "ps"
    end if
  end if

  ; Check if the command-line argument 'lat_name' is provided
  if (isdefined("lat_name")) then
    ; Set value as string
    lat_name = tostring(lat_name)
  else
    ; Default value if the argument is not provided
    lat_name = "lat"
  end if

  ; Check if the command-line argument 'lon_name' is provided
  if (isdefined("lon_name")) then
    ; Set value as string
    lon_name = tostring(lon_name)
  else
    ; Default value if the argument is not provided
    lon_name = "lon"
  end if



  setfileoption("nc", "Format", "NetCDF4")

  f              = addfile(path_data_sigma, "r")
  f_sg           = addfile(path_sg, "r")

; vinth2p requires the lev_p to be expressed in mb [hPa]
; either top-to-bottom or bottom-to-top ordering is allowed

  lev_p           = todouble(lev_p_in)
  lev_p@attr      = "double array"               
  lev_p!0         = "lev_p"                  ; variable/dim name 
  lev_p&lev_p     =  lev_p                   ; create coordinate variable
  lev_p@long_name = "pressure"               ; attach some attributes
  lev_p@units     = "hPa"
  lev_p@positive  = "down"
  g               = 9.80665
                                    ; CAM outputs bottom-to-top
  hybm            = f->$level_name$          ; hybm is the 'sigma' coordinate
  nlev            = dimsizes(hybm)
  nlev            = nlev(0)
  n_plev          = dimsizes(lev_p)
  n_plev          = n_plev(0)
  hybm@positive   = "down"
  hyam            = hybm            ; create a bogus hyam 1D array
  hyam            = 0.0             ; set all values to zero

  P0mb            = 1000.
  if (compute_ps_bool) then
    ps            = exp(f->$surface_pressure_name$)
  else
    ps              = f->$surface_pressure_name$         ; these are in Pa
  end if           
  intyp           = 1
  sg              = f_sg->sg
  zsfc            = sg / g
  ta              = f->ta
  t_bot           = ta(:,nlev-1,:,:)
  zflg            = False
  tflg            = True
  hflg            = True
  needthflg       = False

  if (isfilepresent(path_data_pressure)) then
      ; ; Modify the file name to include the date and time
      ; ; path_out = str_sub_str(path_out, ".nc", "_" + date + ".nc")
      ; print("The file already exists. The new file name is: " + path_out)
      system("rm -f " + path_data_pressure)

  end if
  ; Print the final output path
  ; print("Data will be in output path: " + path_data_pressure)

  do i = 0, dimsizes(variables) - 1
    if (variables(i).eq."zg" .or. variables(i).eq."geopotential") then
      ;print("Will compute geopotential with hydro")
      zflg = True
      needthflg = True
    end if
  end do

  fout = addfile(path_data_pressure, "c")
  do i = 0, dimsizes(variables) - 1
    variable = variables(i)
    if (variable.eq."zg" .or. variable.eq."geopotential") then
      zflg = True
      needthflg = True
    else
      var_data = f->$variable$
      ; printVarSummary(var_data)
      ; print(var_data(1, :, 1, 1))
      if (variable.eq."ta" .or. variable.eq."temperature") then
        varflg = 1
        tflg = False
        ;print("Variable: " + variables(i) + ", varflg: " + varflg)
        var_data_p  = vinth2p_ecmwf(var_data, hyam, hybm, lev_p, ps, intyp, P0mb, 1, True, varflg, t_bot, zsfc)
        var_dimsizes = dimsizes(var_data_p)
        ta_p         = new((/var_dimsizes(1), var_dimsizes(0), var_dimsizes(2), var_dimsizes(3)/), float)
        ta_p         = var_data_p(lev_p|:, time|:, $lat_name$|:, $lon_name$|:)
        ta_p         = ta_p(::-1, :, :, :)
        ; printVarSummary(ta_p)
      elseif (variable.eq."hus" .or. variable.eq."specific_humidity") then
        varflg = 0
        hflg = False
        ;print("Variable: " + variables(i) + ", varflg: " + varflg)
        var_data_p    = vinth2p_ecmwf(var_data, hyam, hybm, lev_p, ps, intyp, P0mb, 1, True, varflg, t_bot, zsfc)
        var_dimsizes  = dimsizes(var_data_p)
        hus_p         = new((/var_dimsizes(1), var_dimsizes(0), var_dimsizes(2), var_dimsizes(3)/), float)
        hus_p         = var_data_p(lev_p|:, time|:, $lat_name$|:, $lon_name$|:)
        hus_p         = hus_p(::-1, :, :, :)
        ; printVarSummary(hus_p)
      else
        varflg = 0
        ;print("Variable: " + variables(i) + ", varflg: " + varflg)
        var_data_p  = vinth2p_ecmwf(var_data, hyam, hybm, lev_p, ps, intyp, P0mb, 1, True, varflg, t_bot, zsfc)
      end if
      copy_VarAtts(var_data, var_data_p)
      ;printVarSummary(var_data_p)
      ;print(var_data_p(1, :, 1, 1))

      ;var_data_p!0 = "time"
      ;var_data_p&0 = f->time
      ;var_data_p&time@units = f->time@units

      ;var_data_p!1 = "plev"
      ;var_data_p!2 = "$lat_name$"
      ;var_data_p!3 = "$lon_name$"
    
      fout->$variable$           = var_data_p
      ;fout->$variable$@name      = variable
      ;fout->$variable$@long_name = var_data@long_name
      ;fout->$variable$@units     = var_data@units
    end if
  end do

  if (tflg .and. needthflg) then
    ;print("Geopotential is requested, interpolating temperature...")
    variable = "ta"
    varflg = 1
    var_data = f->$variable$
  
    var_data_p  = vinth2p_ecmwf(var_data, hyam, hybm, lev_p, ps, intyp, P0mb, 1, True, varflg, t_bot, zsfc)
    var_dimsizes = dimsizes(var_data_p)
    ta_p         = new((/var_dimsizes(1), var_dimsizes(0), var_dimsizes(2), var_dimsizes(3)/), float)
    ta_p         = var_data_p(lev_p|:, time|:, $lat_name$|:, $lon_name$|:)
    ta_p         = ta_p(::-1, :, :, :)

    ;var_data_p!0 = "time"
    ;var_data_p&0 = f->time
    ;var_data_p&time@units = f->time@units

    ;var_data_p!1 = "plev"
    ;var_data_p!2 = "$lat_name$"
    ;var_data_p!3 = "$lon_name$"
  
    ;copy_VarAtts(var_data, var_data_p)
    ;fout->$variable$           = var_data_p
    ;fout->$variable$@name      = variable
    ;fout->$variable$@long_name = var_data@long_name
    ;fout->$variable$@units     = var_data@units
  end if

  if (hflg .and. needthflg) then
    variable = "hus"
    varflg = 0
    var_data = f->$variable$
  
  
    var_data_p    = vinth2p_ecmwf(var_data, hyam, hybm, lev_p, ps, intyp, P0mb, 1, True, varflg, t_bot, zsfc)
    var_dimsizes  = dimsizes(var_data_p)
    hus_p         = new((/var_dimsizes(1), var_dimsizes(0), var_dimsizes(2), var_dimsizes(3)/), float)
    hus_p         = var_data_p(lev_p|:, time|:, $lat_name$|:, $lon_name$|:)
    hus_p         = hus_p(::-1, :, :, :)

    ;var_data_p!0 = "time"
    ;var_data_p&0 = f->time
    ;var_data_p&time@units = f->time@units

    ;var_data_p!1 = "plev"
    ;var_data_p!2 = "$lat_name$"
    ;var_data_p!3 = "$lon_name$"
  
    ;copy_VarAtts(var_data, var_data_p)
    ;fout->$variable$           = var_data_p
    ;fout->$variable$@name      = variable
    ;fout->$variable$@long_name = var_data@long_name
    ;fout->$variable$@units     = var_data@units
  end if

  ;if (isfilepresent("test_out.nc")) then
  ;  system("rm -f test_out.nc")
  ;end if
  ;outputFile = addfile("test_out.nc", "c")
  

  if (zflg) then
    surface_pressure = 1013.25
    tas = f->tas
    ; printVarSummary(tas)
    dimsizes_ta = dimsizes(ta_p)
    tas_p = new((/1, dimsizes_ta(1), dimsizes_ta(2), dimsizes_ta(3)/), float)
    tas_p(0, :, :, :) = tas
    tas_p!0 = "lev_p"
    tas_p&lev_p = (/todouble(surface_pressure)/)
    ta_wsurf        = array_append_record(tas_p, ta_p, 0)
    ta_wsurf_hydro  = ta_wsurf(time|:, $lat_name$|:, $lon_name$|:, lev_p|:)
    ;printVarSummary(ta_wsurf_hydro)
    hus_wsurf = new((/dimsizes_ta(0) + 1, dimsizes_ta(1), dimsizes_ta(2), dimsizes_ta(3)/), float)
    ;printVarSummary(hus_p)
    hus_wsurf(0, :, :, :)  = hus_p(0, :, :, :)
    hus_wsurf(1:, :, :, :) = hus_p
    hus_wsurf&lev_p(0) = todouble(surface_pressure)
    hus_wsurf_hydro  = hus_wsurf(time|:, $lat_name$|:, $lon_name$|:, lev_p|:)
    ;printVarSummary(hus_wsurf_hydro)

    tkv = ta_wsurf_hydro * (1. + 0.61 * hus_wsurf_hydro)
    dimsizes_hydro = dimsizes(tkv)
    pressure = new(dimsizes_hydro, float, 0.0)

    do plev = 0, n_plev - 1
      pressure(:, :, :, n_plev - plev) = tofloat(lev_p(plev))
    end do
    pressure(:, :, :, 0) = ps * 0.01
    pressure@positive   = "up"
    ;printVarSummary(pressure)

    ;zsfc_wtime = new((/dimsizes_ta(1), dimsizes_ta(2), dimsizes_ta(3)/), float, 0.0)
    ;do tidx = 0, dimsizes_ta(1) - 1
    ;  zsfc_wtime(tidx, :, :) = zsfc
    ;end do
    ;printVarSummary(zsfc)
    ;printVarSummary(ps)
    zsfc_wtime = conform(ps, zsfc, (/1, 2/))
    ;printVarSummary(zsfc_wtime)
    
    ;tkv = ta_p * (1. + 0.61 * hus_p)

    ;variable          = "ta"
    ;outputFile->ta = ta_p
    ;outputFile->hus = hus_p
    ;outputFile->pressure = pressure
    ;outputFile->zsfc = zsfc_wtime
    ;outputFile->tkv = tkv
    Z  = hydro(pressure,tkv,zsfc_wtime)
    copy_VarCoords(ta_wsurf_hydro, Z)
    ;printVarSummary(Z)
    ;outputFile->zg = Z
    zg          = new((/dimsizes_hydro(0), n_plev, dimsizes_hydro(1), dimsizes_hydro(2)/), float)
    do plev = 0, n_plev - 1
      zg(:,plev,:,:) = Z(time|:, lev_p|n_plev - plev, $lat_name$|:, $lon_name$|:)
    end do
    ;printVarSummary(zg)
    ;len_zgtime = dimsizes(zg&time)
    ;time = ispan(0, len_zgtime-1, 1)
    ;delete(zg&time)
    ;zg!0 = "time"
    ;zg&time = time
    fout->zg = zg
    fout->zg@long_name = "geopotential height"
    fout->zg@units = "gpm"
    ;printVarSummary(zg)
    fout->zg = zg
    ;print("Done computing zg.")
  elseif (include_ac_zg) then
    ac_zg_in    = f->$include_zg_name$
    ;printVarSummary(ac_zg_in)
    ac_zg_lev_p = f->$include_zg_paxis$
    ac_zg_lev_p = ac_zg_lev_p * 0.01
    ;printVarSummary(ac_zg_lev_p)
    var_dimsizes = dimsizes(var_data_p)
    ;print(var_dimsizes)
    ac_zg = new(var_dimsizes, float)
    n_plev_zg = dimsizes(ac_zg_lev_p)
    n_plev_zg = n_plev_zg(0)
    ;print(n_plev_zg)
    do plev = 0, n_plev_zg - 1
      ;print(lev_p)
      ;print(ac_zg_lev_p(plev))
      plev_ind = ind(abs(lev_p - ac_zg_lev_p(plev)) .lt. 0.001)
      ;print(plev_ind)
      ;printVarSummary(plev_ind)
      ac_zg(:,plev_ind,:,:) = ac_zg_in(:,plev,:,:)
    end do
    copy_VarAtts(ac_zg_in, ac_zg)
    copy_VarCoords(var_data_p, ac_zg)
    ;print()
    ;ac_zg!1 = var_data_p!1
    ;ac_zg&lev_p = var_data_p&lev_p
    ;printVarSummary(ac_zg)
    fout->$include_zg_name$ = ac_zg
  end if
end