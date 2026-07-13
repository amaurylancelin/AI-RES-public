; @author: Amaury Lancelin
; @date: 2025-06-25
;*********************************************
; Compute geopotential height from pressure, virtual temperature and surface geopotential using the hydro function
; Personal remark: since it uses the hydrostatic equation, (integrating from a pressure level to the next one) we maybe need to include a sufficentlly high number of levels to get a good approximation of the geopotential height.
;*********************************************  
begin
;*************************************************
; read in data
;*************************************************
; CHANGE THE PATH TO YOUR DATA FILE
; Argument to pass to function:
; year: int
  print("=============== Computing 'zg' with NCL 'hydro' =================")
  path_data_prepa = tostring(path_data_prepa)
  path_data_zg = tostring(path_data_zg)
  print("path_data_prepa = " + path_data_prepa)
  print("path_data_zg = " + path_data_zg)


  path_data=path_data_prepa
  path_out = path_data_zg
  ; path_src = "/path/to/work/PlaSim-emulator-diagnosis/PlaSim-technical/data_plevel/train_val_test_data/prepared_4_hydro/"
  ; path_data = path_src + "data_" + year + "_hydro.nc"
  ; path_dst = "/path/to/work/PlaSim-emulator-diagnosis/PlaSim-technical/data_plevel/zg/"
  ; path_out = path_dst + "data_" + year + "_zg.nc"

  ; Get the current date and time
  date = systemfunc("date +%Y-%m-%d_%H-%M")
  ; Check if the file already exists
  if (isfilepresent(path_out)) then
      ; ; Modify the file name to include the date and time
      ; ; path_out = str_sub_str(path_out, ".nc", "_" + date + ".nc")
      ; print("The file already exists. The new file name is: " + path_out)
      system("rm -f " + path_out)

  end if
  ; Print the final output path
  print("Data will be in output path: " + path_out)



  in1 = addfile(path_data, "r")
  p   = in1->pressure(:,:,:,:)
  tkv  = in1->tkv(:,:,:,:)
  zsfc = in1->zsfc(:,:,:)


  Z  = hydro(p,tkv,zsfc)
  copy_VarCoords(tkv, Z)
  ; print Z coords
  ; printVarSummary(Z)
  ; ; print Z time coordinate
  ; ; print("Z time coordinate: " + Z&time)
  ; ; convert Z time coordinate to int
  len_Ztime = dimsizes(Z&time)
  ; create a array of the same size as Z&time with range(0, len_Ztime-1)
  time = ispan(0, len_Ztime-1, 1)
  ; time@units = "hours since 0000-01-01 00:00:0.0"
  ; time@calendar = "gregorian"
  ; delete Z&time
  delete(Z&time)
  Z!2 = "time"
  Z&time = time
  ; time = Z&time
  



  Z@long_name = "geopotential height"
  Z@units     = "gpm"

  ;save Z in a netCDF file
  system("rm -f " + path_out)
  fout = addfile(path_out,"c")
  ; fout->time = time
  fout->zg = Z ; An error will be raised because of the 'time' dimension datatype... Need to fix this. But the computation works.
  fout->zg@long_name = "geopotential height"
  fout->zg@units     = "gpm"
  ; ; add history attribute
  ; fout->history = "computed with 'hydro' function with NCL"

  ;fout->close()
  ;**************************************************
print("Done computing zg.")
end
