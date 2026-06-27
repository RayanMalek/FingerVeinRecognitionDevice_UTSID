function varargout = demo(varargin)
% DEMO M-file for demo.fig
%      DEMO, by itself, creates a new DEMO or raises the existing
%      singleton*.
%
%      H = DEMO returns the handle to a new DEMO or the handle to
%      the existing singleton*.
%
%      DEMO('CALLBACK',hObject,eventData,handles,...) calls the local
%      function named CALLBACK in DEMO.M with the given input arguments.
%
%      DEMO('Property','Value',...) creates a new DEMO or raises the
%      existing singleton*.  Starting from the left, property value pairs are
%      applied to the GUI before demo_OpeningFcn gets called.  An
%      unrecognized property name or invalid value makes property application
%      stop.  All inputs are passed to demo_OpeningFcn via varargin.
%
%      *See GUI Options on GUIDE's Tools menu.  Choose "GUI allows only one
%      instance to run (singleton)".
%
% See also: GUIDE, GUIDATA, GUIHANDLES

% Edit the above text to modify the response to help demo

% Last Modified by GUIDE v2.5 27-Nov-2017 16:37:42

% Begin initialization code - DO NOT EDIT
gui_Singleton = 1;
gui_State = struct('gui_Name',       mfilename, ...
                   'gui_Singleton',  gui_Singleton, ...
                   'gui_OpeningFcn', @demo_OpeningFcn, ...
                   'gui_OutputFcn',  @demo_OutputFcn, ...
                   'gui_LayoutFcn',  [] , ...
                   'gui_Callback',   []);
if nargin && ischar(varargin{1})
    gui_State.gui_Callback = str2func(varargin{1});
end

if nargout
    [varargout{1:nargout}] = gui_mainfcn(gui_State, varargin{:});
else
    gui_mainfcn(gui_State, varargin{:});
end
% End initialization code - DO NOT EDIT


% --- Executes just before demo is made visible.
function demo_OpeningFcn(hObject, eventdata, handles, varargin)
FunctionName = 'demo.m';
FunctionDir = which(FunctionName);
FunctionDir = FunctionDir(1:end-length(FunctionName));
addpath(genpath(FunctionDir));
% addpath('Ulcc.Toolbox');

%% Init camera
%% C-Cam BCi5
%vid = videoinput('dcam', 1, 'F7_Y8_1280x1024');
vid = videoinput('dcam', 1, 'Y8_1280x960');
%%vid.ROIPosition = [364 336 672 380];
ROI_XOffset = 425;
%%ROI_YOffset = 399;
ROI_YOffset = 385;
ROI_Width = 648;
ROI_Height = 340;

%% Guppy PRO F125C
%% vid = videoinput('dcam', 1, 'F7_Y8_1292x964');
%% ROI_XOffset = 77;
%% ROI_YOffset = 365;
%% ROI_Width = 1095;
%% ROI_Height = 590;

vid.ROIPosition = [ROI_XOffset ROI_YOffset ROI_Width ROI_Height];

src = getselectedsource(vid);
src.Brightness = 75;
src.Shutter = 40;

handles.vid_handle = vid;

%% Init USB lightbox
% vendorid/deviceid to search for
[Status, Index, Count] = Ulcc_Search(0);

if (Status == 0)
	% open current device
%    if (Count ==2)
%        Index = Index + 1;
%    end
    [Status, handles.ulcc_handle] = Ulcc_Open(Index);
    [Status, SerialNumber, Description, Identification, Version] = Ulcc_GetInformation(handles.ulcc_handle);
    if (Description ~= 'Usb_Io.Ulcc r1 A')
        fprintf('Usb_Io.Ulcc r1 A not found\n');
        % close the connection
        Status = Ulcc_Close(Handle);
        % increment to next one.
        Index = Index + 1;
        % open second device
        [Status, Handle] = Ulcc_Open(Index);
        % Get Info
        [Status, SerialNumber, Description, Identification, Version] = Ulcc_GetInformation(Handle);
        % check if we have revision 2, port B
        if (Description ~= 'Usb_Io.Ulcc r2 B')
            fprintf('Usb_Io.Ulcc r2 B not found\n');
            Status = Ulcc_Close(Handle);
            exit(0);
        end;
    end;
else
    error('VeinCap:init', 'Could not open USB lightbox');
    exit(0);
end

% Disable some buttons
set(handles.butMatch, 'Enable', 'off');
set(handles.butSave, 'Enable', 'off');
set(handles.butSetAsTpl, 'Enable', 'off');
set(handles.radiobutton3, 'Enable', 'off');
set(handles.radiobutton4, 'Enable', 'off');
set(handles.radiobutton6, 'Enable', 'off');
set(handles.radiobutton7, 'Enable', 'off');

% Choose default command line output for demo
handles.output = hObject;

% Update handles structure
guidata(hObject, handles);

function varargout = demo_OutputFcn(hObject, eventdata, handles) 
% Get default command line output from handles structure
varargout{1} = handles.output;

vid = handles.vid_handle;
a = vid.ROIPosition;
hImg =  image( zeros(a(4),a(3),1), 'Parent', handles.camPreview  );
preview(vid, hImg);
stoppreview(vid);
preview(vid, hImg);
% Update handles structure
guidata(hObject, handles);

% --- Executes on button press in butLight.
function butLight_Callback(hObject, eventdata, handles)
vid = handles.vid_handle;

set(handles.butLight, 'Enable', 'off');    
% stoppreview(vid);
% triggerconfig(vid, 'manual'); % Set to manual to increase speed
% start(vid)

pwms = zeros(8,1);
r = 20;

% Led positions in the image
led_pos = zeros(8,2);
led_pos(:,2) = [183,187,185,187,190,191,191,192]; % y
led_pos(:,1) = [620,538,463,387,306,227,144, 63]; % x



%% Poging 3
 
% for j=1:8
%      Ulcc_Set_Light(handles.ulcc_handle, j, 70/255);
% end
% pause(1)
% frame = getsnapshot(vid);
% %[~,edges] = lee_region(im2double(frame),4,40);
% [~,edges] = kono_region(im2double(frame),5);
% for j=1:8
%      Ulcc_Set_Light(handles.ulcc_handle, j, 0);
% end
% 
% w = edges(2,:) - edges(1,:);
%  for i=1:8
%      p = w(led_pos(i,1) - r:led_pos(i,1) + r);
%      pwms(i) = mean(p)/10;
%      Ulcc_Set_Light(handles.ulcc_handle, i, pwms(i)/255);
%  end     


%% Poging 2
% pwms = 0:0.04:0.8;
% 
% % Overdrachts matrix
% la = zeros([8,8,length(pwms)]);
% for k=1:8 % Per LED
%     for j=1:length(pwms)
%         Ulcc_Set_Light(handles.ulcc_handle, k, pwms(j));
%         pause(0.1)
%         frame = getsnapshot(vid);
%         for i=1:8 % Per measurement position    
%             p = frame(led_pos(i,2) - r:led_pos(i,2) + r, led_pos(i,1) - r:led_pos(i,1) + r);
%             la(k,i,j)= mean2(p);
%         end        
%     end
%     Ulcc_Set_Light(handles.ulcc_handle, k, 0);
% end
% 
% % Plot alle acht overdrachten
% figure;
% for i=1:8
%     subplot(4,2,i)
%     plot(pwms,squeeze(la(i,:,:))')
%     title(strcat('Active LED: ', num2str(i)));
% end
% 
% % figure
% % hold all
% % for i=1:8
% %     plot(pwms*100,squeeze(la(i,i,:))')
% % end
% % hold off
% % xlabel('LED intensity (%)')
% % ylabel('Mean intensity value')
% % legend('pos 1','pos 2','pos 3','pos 4','pos 5','pos 6','pos 7','pos 8')
% 
% % Fit lines
% A = zeros(8);
% b = zeros(8);
% for i=1:8
%     for j=1:8
%         values = squeeze(la(i,j,:));
%         fi = find(values>0,1,'first'); % Index of first non-zero element
%         if (isempty(fi) || size(values(fi:end),1) <= 2)
%             A(i,j) = 0;
%         else
%             brob = robustfit(pwms(fi:end),values(fi:end));
%             b(i,j) = brob(1);
%             A(i,j) = brob(2);
%         end
%     end
% end
% A
% 
% %mask = ones(8);
% mask = diag(ones(7,1),1) + diag(ones(7,1),-1) + eye(8);
% y = ones(8,1)*50;
% x = (A.*mask)\(y-sum(b.*mask,1)')
% y = A*x + sum(b.*mask,1)'
% 
% for a=find(x>0)'
%     if(x(a) > 0.8)
%         x(a) = 0.8;
%     end
%     Ulcc_Set_Light(handles.ulcc_handle, int32(a), x(a));
% end

%% Poging 1
% Turn off lights
for j=1:8
    Ulcc_Set_Light(handles.ulcc_handle, j, 0);   
end

max_pwm = 0.8;
pwm_step_size = 0.04;
grey_thr = 80;
grey_dev = 20/100; % Deviation percentage for grey threshold

[X,Y] = meshgrid(-r:r,-r:r);
N = X.^2 + Y.^2 <= r^2; % Neighbourhood mask

means = zeros(8,1);
stds = zeros(8,1);

pause(0.1)
fprintf('Adjusting lights\n');
%for j=1:8
%for j=8:-1:1
%%
%==========================USING C++=======================================
tic;
% [pwms,means,stds]=AdjustLED(vid, led_pos, grey_thr, grey_dev, pwm_step_size, max_pwm, handles.ulcc_handle);
[pwms,means,stds] = newIC(vid, led_pos, handles.ulcc_handle);
%%%%%%%%%%%%%%%%%%%%%%ADJUST LED%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
% for j=[8,1,7,2,6,3,5,4]    
%     pwm = 0;
%     done = false;
%     fprintf('Adjusting LED: %d ...', j);
%     while ~done
% %         frame=test2(vid);
%         frame = getsnapshot(vid);
%         
%         %p = frame(led_pos(j,2) - 40:led_pos(j,2) + 40, led_pos(j,1) - 20:led_pos(j,1) + 20);
% %         p=test1(led_pos,j,frame);
%         p = frame(led_pos(j,2) - r:led_pos(j,2) + r, led_pos(j,1) - r:led_pos(j,1) + r);
%         %%p=p.*uint8(N);
%         %%p1 = mean2(p(find(N)));
%         mgi = mean2(p); % Mean grey intensity
%         means(j) = mgi;
%         stds(j) = std2(p);
%         if mgi < grey_thr
% %             To dark
%             pwm = pwm + pwm_step_size;
%             if pwm > max_pwm
%                 pwm = max_pwm;
%             end
%         else
% %             To light
%             pwm = pwm - pwm_step_size;
%             if pwm < 0
%                 pwm = 0;
%             end
%         end
%         
% %         fprintf('\tPWM value: %0.2f\n',pwm);
%         if pwm == max_pwm || pwm == 0 || (mgi > grey_thr*(1-grey_dev) && mgi < grey_thr*(1+grey_dev))
%             done = true;
% %             fprintf('\tDone !\n');
%         end
%         pwms(j) = pwm;
%         Ulcc_Set_Light(handles.ulcc_handle, j, pwm);
% %         callMatFunc(handles.ulcc_handle,j,pwm);
%         pause(0.1)
% %         test4;
% 
%     end
%     fprintf(' done !\n');
% end
%%%%%%%%%%%%%%%%%%%ADJUST LED%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
%%
toc;
fprintf('Light values\n');
fprintf('LED\t PWM\t mean\t std\n')
for i=1:8
    fprintf('%d\t%0.2f\t%3.1f\t%3.1f\n',i,pwms(i),means(i),stds(i));
end
fprintf('\n');
% Measure intensities
pause(0.1)
frame = getsnapshot(vid);
y_measured = zeros(8,1);
disp('the average gray levels in each detecting region:');
for i=1:8 % Per measurement position    
    p = frame(led_pos(i,2) - r:led_pos(i,2) + r, led_pos(i,1) - r:led_pos(i,1) + r);
    y_measured(i) = mean2(p);
    disp(num2str(y_measured(i)));
end 
fprintf('\n');
disp(['the mean of 8 average gray levels in detecting regions: ', num2str(mean(y_measured))]);
disp(['the standard deviation of 8 mean gray levels in detecting regions: ', num2str(std(y_measured))]);
% % Enable preview again
% stop(vid)
% hImg =  imshow(frame,[], 'Parent', handles.camPreview  );
% preview(vid, hImg);

% Set slider values
set(handles.slider1,'Value',pwms(1)); set(handles.slider1val,'String', num2str(pwms(1)));
set(handles.slider2,'Value',pwms(2)); set(handles.slider2val,'String', num2str(pwms(2)));
set(handles.slider3,'Value',pwms(3)); set(handles.slider3val,'String', num2str(pwms(3)));
set(handles.slider4,'Value',pwms(4)); set(handles.slider4val,'String', num2str(pwms(4)));
set(handles.slider5,'Value',pwms(5)); set(handles.slider5val,'String', num2str(pwms(5)));
set(handles.slider6,'Value',pwms(6)); set(handles.slider6val,'String', num2str(pwms(6)));
set(handles.slider7,'Value',pwms(7)); set(handles.slider7val,'String', num2str(pwms(7)));
set(handles.slider8,'Value',pwms(8)); set(handles.slider8val,'String', num2str(pwms(8)));

set(handles.butLight, 'Enable', 'on');
% Update handles structure
guidata(hObject, handles);    

% --- Executes on button press in butLightOff.
function butLightOff_Callback(hObject, eventdata, handles)
% src = getselectedsource(handles.vid_handle);
% src.Brightness = 75;
% src.Shutter = 40;


% Turn off lights
for j=1:8
    Ulcc_Set_Light(handles.ulcc_handle, j, 0);   
end

% Enable light button
set(handles.butLight, 'Enable', 'on');

% Set slider values
set(handles.slider1,'Value',0); set(handles.slider1val,'String', '0');
set(handles.slider2,'Value',0); set(handles.slider2val,'String', '0');
set(handles.slider3,'Value',0); set(handles.slider3val,'String', '0');
set(handles.slider4,'Value',0); set(handles.slider4val,'String', '0');
set(handles.slider5,'Value',0); set(handles.slider5val,'String', '0');
set(handles.slider6,'Value',0); set(handles.slider6val,'String', '0');
set(handles.slider7,'Value',0); set(handles.slider7val,'String', '0');
set(handles.slider8,'Value',0); set(handles.slider8val,'String', '0');

% Update handles structure
guidata(hObject, handles);


% --- Executes on button press in butSave.
% added saving of veins image as well, first capture, set as template,
% match, after those steps saving is possible
function butSave_Callback(hObject, eventdata, handles)
% Get frame, and write to file
dt = datestr(now, 'yymmdd-HHMMSS');
%figure; imshow(handles.img_cap,[]);
imwrite(handles.img_cap, strcat('demo_image_', dt, '.png'), 'bitdepth', 8);
%imwrite(handles.img_cap_veins, strcat('demo_veins_', dt, '.png'), 'bitdepth', 1);


% --- Executes on button press in butCapture.
function butCapture_Callback(hObject, eventdata, handles)
% hObject    handle to butCapture (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)
AVG_CNT = 16;
for i = 1:AVG_CNT
    frame_raw = getsnapshot(handles.vid_handle);
    frame_double = im2double(frame_raw);
    if (i == 1)
        frame = frame_double;
    else
        frame = frame + frame_double;
    end
end
frame = frame / AVG_CNT;
imshow(frame,[],'Parent', handles.imgCap);
handles.img_cap = frame;
handles.img_cap_veins = [];

set(handles.butSave, 'Enable', 'on');
set(handles.butSetAsTpl, 'Enable', 'on');
set(handles.butMatch, 'Enable', 'on');

set(handles.cap_disp_mode,'SelectedObject',handles.radiobutton2);
set(handles.radiobutton3, 'Enable', 'off');
set(handles.radiobutton4, 'Enable', 'off');

% Update handles structure
guidata(hObject, handles);




% --- Executes on button press in butMatch.
function butMatch_Callback(hObject, eventdata, handles)
% hObject    handle to butMatch (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)
sigma = 5;
if isempty(handles.img_tpl_veins)
    [region,edgs] = lee_region(handles.img_tpl, 4, 40);
    [handles.img_tpl,region] = huang_normalise(handles.img_tpl,region,edgs);
    tmp = miura_max_curvature(handles.img_tpl,region,sigma);
    handles.img_tpl_veins = binarize(tmp,'median');
    
    
end
[region,edgs] = lee_region(handles.img_cap, 4, 40);
[handles.img_cap,region] = huang_normalise(handles.img_cap,region,edgs);
tmp = miura_max_curvature(handles.img_cap,region,sigma);
handles.img_cap_veins = binarize(tmp,'median');

score = miura_match(double(handles.img_tpl_veins), double(handles.img_cap_veins),50,100);
fprintf('Match score: %3.2f%%\n', score*200);

set(handles.text1,'String', strcat('Match score: ', num2str(score*200,'%3.2f'),'%'));

set(handles.butMatch, 'Enable', 'off');
set(handles.radiobutton3, 'Enable', 'on');
set(handles.radiobutton4, 'Enable', 'on');
set(handles.radiobutton6, 'Enable', 'on');
set(handles.radiobutton7, 'Enable', 'on');

% Update handles structure
guidata(hObject, handles);


% --- Executes on button press in butSetAsTpl.
function butSetAsTpl_Callback(hObject, eventdata, handles)
% hObject    handle to butSetAsTpl (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)
imshow(handles.img_cap,[],'Parent', handles.imgTpl);
handles.img_tpl_veins = [];
handles.img_tpl = handles.img_cap;

set(handles.butSetAsTpl, 'Enable', 'off');
set(handles.tpl_disp_mode,'SelectedObject',handles.radiobutton5);
set(handles.radiobutton6, 'Enable', 'off');
set(handles.radiobutton7, 'Enable', 'off');
set(handles.text1,'String', 'Match score: ?');

% Update handles structure
guidata(hObject, handles);


% --- Executes when selected object is changed in cap_disp_mode.
function cap_disp_mode_SelectionChangeFcn(hObject, eventdata, handles)
% hObject    handle to the selected object in cap_disp_mode 
% eventdata  structure with the following fields (see UIBUTTONGROUP)
%	EventName: string 'SelectionChanged' (read only)
%	OldValue: handle of the previously selected object or empty if none was selected
%	NewValue: handle of the currently selected object
% handles    structure with handles and user data (see GUIDATA)
view = get(hObject, 'String');
if strcmp(view,'Veins')
    imshow(handles.img_cap_veins,[],'Parent', handles.imgCap);
end
if strcmp(view,'Image')
    imshow(handles.img_cap,[],'Parent', handles.imgCap);
end
if strcmp(view,'Overlay')
    rgb = zeros([size(handles.img_cap) 3]);
    rgb(:,:,1) = handles.img_cap;
    rgb(:,:,2) = handles.img_cap + 0.2*handles.img_cap_veins;
    rgb(:,:,3) = handles.img_cap;
    imshow(rgb,'Parent', handles.imgCap);
end    
% Update handles structure
guidata(hObject, handles);

% --- Executes when selected object is changed in tpl_disp_mode.
function tpl_disp_mode_SelectionChangeFcn(hObject, eventdata, handles)
% hObject    handle to the selected object in tpl_disp_mode 
% eventdata  structure with the following fields (see UIBUTTONGROUP)
%	EventName: string 'SelectionChanged' (read only)
%	OldValue: handle of the previously selected object or empty if none was selected
%	NewValue: handle of the currently selected object
% handles    structure with handles and user data (see GUIDATA)
view = get(hObject, 'String');
if strcmp(view,'Veins')
    imshow(handles.img_tpl_veins,[],'Parent', handles.imgTpl);
end
if strcmp(view,'Image')
    imshow(handles.img_tpl,[],'Parent', handles.imgTpl);
end
if strcmp(view,'Overlay')
    rgb = cat(3, handles.img_tpl, handles.img_tpl, handles.img_tpl);
    rgb(:,:,2) = handles.img_tpl + 0.2*handles.img_tpl_veins;
    imshow(rgb,'Parent', handles.imgTpl);
end  
% Update handles structure
guidata(hObject, handles);

function updateLog(handles,msg)
val = get(handles.demoLog,'String');
if(size(val,1)~= 12)
    new_val = [val; msg];
else
    new_val = [val(1:11,:); msg];
end
set(handles.demoLog,'String', new_val);

% --- Executes during object deletion, before destroying properties.
function figure1_DeleteFcn(hObject, eventdata, handles)
% hObject    handle to figure1 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)
% --- Executes during object deletion, before destroying properties.
Ulcc_Close(handles.ulcc_handle);


% --- Executes on selection change in demoLog.
function demoLog_Callback(hObject, eventdata, handles)
% hObject    handle to demoLog (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)

% Hints: contents = cellstr(get(hObject,'String')) returns demoLog contents as cell array
%        contents{get(hObject,'Value')} returns selected item from demoLog

% --- Executes on slider movement.
function slider1_Callback(hObject, eventdata, handles)
% hObject    handle to slider1 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)

slider_value = get(hObject,'Value');
Ulcc_Set_Light(handles.ulcc_handle, 1, slider_value);
set(handles.slider1val,'String', num2str(slider_value,2));


% --- Executes on slider movement.
function slider2_Callback(hObject, eventdata, handles)
% hObject    handle to slider2 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)

slider_value = get(hObject,'Value');
Ulcc_Set_Light(handles.ulcc_handle, 2, slider_value);
set(handles.slider2val,'String', num2str(slider_value,2));

% --- Executes on slider movement.
function slider3_Callback(hObject, eventdata, handles)
% hObject    handle to slider3 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)

slider_value = get(hObject,'Value');
Ulcc_Set_Light(handles.ulcc_handle, 3, slider_value);
set(handles.slider3val,'String', num2str(slider_value,2));

% --- Executes on slider movement.
function slider4_Callback(hObject, eventdata, handles)
% hObject    handle to slider4 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)

slider_value = get(hObject,'Value');
Ulcc_Set_Light(handles.ulcc_handle, 4, slider_value);
set(handles.slider4val,'String', num2str(slider_value,2));

% --- Executes on slider movement.
function slider5_Callback(hObject, eventdata, handles)
% hObject    handle to slider5 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)

slider_value = get(hObject,'Value');
Ulcc_Set_Light(handles.ulcc_handle, 5, slider_value);
set(handles.slider5val,'String', num2str(slider_value,2));

% --- Executes on slider movement.
function slider6_Callback(hObject, eventdata, handles)
% hObject    handle to slider6 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)

slider_value = get(hObject,'Value');
Ulcc_Set_Light(handles.ulcc_handle, 6, slider_value);
set(handles.slider6val,'String', num2str(slider_value,2));

% --- Executes on slider movement.
function slider7_Callback(hObject, eventdata, handles)
% hObject    handle to slider7 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)

slider_value = get(hObject,'Value');
Ulcc_Set_Light(handles.ulcc_handle, 7, slider_value);
set(handles.slider7val,'String', num2str(slider_value,2));

% --- Executes on slider movement.
function slider8_Callback(hObject, eventdata, handles)
% hObject    handle to slider8 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)

slider_value = get(hObject,'Value');
Ulcc_Set_Light(handles.ulcc_handle, 8, slider_value);
set(handles.slider8val,'String', num2str(slider_value,2));


% --- Executes during object creation, after setting all properties.
function slider4_CreateFcn(hObject, eventdata, handles)
% hObject    handle to slider4 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    empty - handles not created until after all CreateFcns called

% Hint: slider controls usually have a light gray background.
if isequal(get(hObject,'BackgroundColor'), get(0,'defaultUicontrolBackgroundColor'))
    set(hObject,'BackgroundColor',[.9 .9 .9]);
end


% --- Executes during object creation, after setting all properties.
function slider5_CreateFcn(hObject, eventdata, handles)
% hObject    handle to slider5 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    empty - handles not created until after all CreateFcns called

% Hint: slider controls usually have a light gray background.
if isequal(get(hObject,'BackgroundColor'), get(0,'defaultUicontrolBackgroundColor'))
    set(hObject,'BackgroundColor',[.9 .9 .9]);
end


% --- Executes on slider movement.
function slider11_Callback(hObject, eventdata, handles)
% hObject    handle to slider6 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)

% Hints: get(hObject,'Value') returns position of slider
%        get(hObject,'Min') and get(hObject,'Max') to determine range of slider


% --- Executes during object creation, after setting all properties.
function slider6_CreateFcn(hObject, eventdata, handles)
% hObject    handle to slider6 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    empty - handles not created until after all CreateFcns called

% Hint: slider controls usually have a light gray background.
if isequal(get(hObject,'BackgroundColor'), get(0,'defaultUicontrolBackgroundColor'))
    set(hObject,'BackgroundColor',[.9 .9 .9]);
end


% --- Executes during object creation, after setting all properties.
function slider7_CreateFcn(hObject, eventdata, handles)
% hObject    handle to slider7 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    empty - handles not created until after all CreateFcns called

% Hint: slider controls usually have a light gray background.
if isequal(get(hObject,'BackgroundColor'), get(0,'defaultUicontrolBackgroundColor'))
    set(hObject,'BackgroundColor',[.9 .9 .9]);
end


% --- Executes on slider movement.
function slider13_Callback(hObject, eventdata, handles)
% hObject    handle to slider8 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    structure with handles and user data (see GUIDATA)

% Hints: get(hObject,'Value') returns position of slider
%        get(hObject,'Min') and get(hObject,'Max') to determine range of slider


% --- Executes during object creation, after setting all properties.
function slider8_CreateFcn(hObject, eventdata, handles)
% hObject    handle to slider8 (see GCBO)
% eventdata  reserved - to be defined in a future version of MATLAB
% handles    empty - handles not created until after all CreateFcns called

% Hint: slider controls usually have a light gray background.
if isequal(get(hObject,'BackgroundColor'), get(0,'defaultUicontrolBackgroundColor'))
    set(hObject,'BackgroundColor',[.9 .9 .9]);
end
