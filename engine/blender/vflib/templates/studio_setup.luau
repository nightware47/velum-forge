--!nocheck
--[[
	Velum Forge - generated Studio setup for "__ASSET__" (tools/blender/sclib/export.py).
	DO NOT EDIT BY HAND: re-export from Blender instead.

	1. Import __ASSET__.fbx with the 3D Importer (File Dimensions: Studs) into Workspace.
	2. Select the imported Model.
	3. Paste this whole file into the Command Bar and press Enter (or run it through the
	   Roblox Studio MCP `execute_luau` tool). Re-running is safe: it replaces what it created.

	Optional: upload the three palette PNGs (textures/) and paste their asset ids below to give
	every "solid" part a SurfaceAppearance with roughness/metalness. Without ids the importer's
	colour TextureID is kept.
]]
local TEXTURE_IDS = {
	Color = "", -- rbxassetid://...  (__ASSET__ ColorMap PNG)
	Normal = "", -- rbxassetid://...  (__ASSET__ NormalMap OpenGL PNG)
	Roughness = "", -- rbxassetid://...  (__ASSET__ RoughnessMap PNG)
	Metalness = "", -- rbxassetid://...  (__ASSET__ MetalnessMap PNG)
}

-- Optional per-texture-set SurfaceAppearance overrides for multi-set 2K scenes:
local TEXTURE_SETS = __TEXTURE_SETS__

local HttpService = game:GetService("HttpService")
local CollectionService = game:GetService("CollectionService")
local Selection = game:GetService("Selection")
local ChangeHistoryService = game:GetService("ChangeHistoryService")

local M = HttpService:JSONDecode([==[
__MANIFEST__
]==])

local function v3(t)
	return Vector3.new(t[1], t[2], t[3])
end

local model = Selection:Get()[1]
if model and not model:IsA("Model") then
	model = model:FindFirstAncestorWhichIsA("Model")
end
assert(model, "[sclib] Select the imported " .. M.asset .. " model first")

local recording = ChangeHistoryService:TryBeginRecording("sclib setup " .. M.asset)

local function mark(inst)
	inst:SetAttribute("sclibGenerated", true)
	return inst
end

local function clearGenerated(root)
	for _, d in root:GetDescendants() do
		if d:GetAttribute("sclibGenerated") then
			d:Destroy()
		end
	end
end
clearGenerated(model)

-- Index imported mesh parts (the importer may nest them; earlier runs may have renamed them).
local renamedFrom = {}
for original, info in M.parts do
	if info.rename then
		renamedFrom[info.rename] = original
	end
end
local parts = {}
for _, d in model:GetDescendants() do
	if d:IsA("BasePart") then
		local key = if M.parts[d.Name] then d.Name else renamedFrom[d.Name]
		if key and not parts[key] then
			parts[key] = d
		end
	end
end
for name in M.parts do
	if not parts[name] then
		warn("[sclib] missing imported part: " .. name)
	end
end

-- Solve the asset frame & uniform scale: which of the 24 axis-aligned rotations maps manifest centres onto
-- the imported parts (even when the user scaled the imported Model in Studio).
local ref = parts[M.reference]
assert(ref, "[sclib] reference part missing: " .. M.reference)
local refC = v3(M.parts[M.reference].center)
local axes = { Vector3.xAxis, -Vector3.xAxis, Vector3.yAxis, -Vector3.yAxis, Vector3.zAxis, -Vector3.zAxis }
local best, bestErr, bestScale = CFrame.identity, math.huge, 1
for _, x in axes do
	for _, y in axes do
		if math.abs(x:Dot(y)) < 0.5 then
			local R = CFrame.fromMatrix(Vector3.zero, x, y)
			local sNum, sDen = 0, 0
			for name, p in parts do
				local m = R:VectorToWorldSpace(v3(M.parts[name].center) - refC)
				local w = p.Position - ref.Position
				sNum += w:Dot(m)
				sDen += m:Dot(m)
			end
			local scale = if sDen > 1e-6 then sNum / sDen else 1
			if scale > 0.05 then
				local err = 0
				for name, p in parts do
					local m = R:VectorToWorldSpace(v3(M.parts[name].center) - refC) * scale
					local w = p.Position - ref.Position
					err += (w - m).Magnitude
				end
				if err < bestErr - 1e-3 then
					bestErr, best, bestScale = err, R, scale
				end
			end
		end
	end
end

local function toWorld(p)
	return ref.Position + best:VectorToWorldSpace((v3(p) - refC) * bestScale)
end
local function frameOf(s)
	local pos = toWorld(s.position)
	return CFrame.lookAt(pos, pos + best:VectorToWorldSpace(v3(s.look)), best:VectorToWorldSpace(v3(s.up)))
end
local function hingeFrame(s, invertAxis) -- attachment PrimaryAxis (X) = socket up = hinge axis
	local axis = best:VectorToWorldSpace(v3(s.up))
	if invertAxis then
		axis = -axis
	end
	return CFrame.fromMatrix(toWorld(s.position), axis, best:VectorToWorldSpace(v3(s.look)))
end

-- PrimaryPart (invisible hull box: X = beam, Z = length, scaled to match imported model)
local primary = model:FindFirstChild(M.primary.name)
if not (primary and primary:IsA("BasePart")) then
	primary = Instance.new("Part")
	primary.Name = M.primary.name
end
primary.Size = v3(M.primary.size) * bestScale
primary.CFrame = frameOf(M.primary)
primary.Transparency = 1
primary.CanCollide = false
primary.CanTouch = false
primary.CanQuery = false
primary.CastShadow = false
primary.Massless = false
primary.CustomPhysicalProperties = PhysicalProperties.new(0.7, 0.25, 0.05, 1.0, 1.0)
primary.Anchored = true
primary.TopSurface = Enum.SurfaceType.Smooth
primary.BottomSurface = Enum.SurfaceType.Smooth
primary.Parent = model
model.PrimaryPart = primary

-- Hinged parts are driven by constraints, never welded.
local hinged = {}
for _, h in M.hinges do
	hinged[h.part1] = true
end

local useSurfaceAppearance = TEXTURE_IDS.Color ~= ""
for name, info in M.parts do
	local p = parts[name]
	if not p then
		continue
	end
	local setIds = (info.texture_set and TEXTURE_SETS[info.texture_set]) or nil
	local texIds = (setIds and setIds.Color and setIds.Color ~= "" and setIds) or TEXTURE_IDS
	local useSetSA = (texIds ~= nil and texIds.Color ~= nil and texIds.Color ~= "") or useSurfaceAppearance
	local isBakedRole = info.role == "solid" or string.sub(tostring(info.role or ""), 1, 6) == "baked_"
	if info.role == "glass" or info.role == "neon" then
		for _, c in p:GetChildren() do
			if c:IsA("SurfaceAppearance") then
				c:Destroy()
			end
		end
		if p:IsA("MeshPart") then
			p.TextureID = ""
		end
		p.Color = Color3.new(info.color[1], info.color[2], info.color[3])
	elseif info.role == "paint" then
		local existingSA = p:FindFirstChildWhichIsA("SurfaceAppearance")
		if not existingSA and (not p:IsA("MeshPart") or p.TextureID == "") then
			p.Color = Color3.new(info.color[1], info.color[2], info.color[3])
		end
	elseif useSetSA and isBakedRole and texIds.Color ~= "" then
		for _, c in p:GetChildren() do
			if c:IsA("SurfaceAppearance") then
				c:Destroy()
			end
		end
		local sa = mark(Instance.new("SurfaceAppearance"))
		pcall(function()
			sa.ColorMap = texIds.Color
			if texIds.Normal and texIds.Normal ~= "" then
				sa.NormalMap = texIds.Normal
			end
			if texIds.Roughness and texIds.Roughness ~= "" then
				sa.RoughnessMap = texIds.Roughness
			end
			if texIds.Metalness and texIds.Metalness ~= "" then
				sa.MetalnessMap = texIds.Metalness
			end
		end)
		sa.Parent = p
		if p:IsA("MeshPart") then
			p.TextureID = ""
		end
	end
	if info.material then
		pcall(function()
			p.Material = Enum.Material[info.material]
		end)
	end
	p.Transparency = info.transparency or 0
	p.CanCollide = (info.collide == true) and name ~= "LeaningPost"
	p.CanTouch = false
	p.CanQuery = p.CanCollide
	p.CastShadow = info.role ~= "glass" and info.role ~= "neon"
	p.Anchored = true
	p.Massless = not hinged[name]
	if hinged[name] then
		p.CustomPhysicalProperties = PhysicalProperties.new(0.25, 0.1, 0.0, 1.0, 1.0)
	end
	if p:IsA("MeshPart") then
		pcall(function()
			p.CollisionFidelity = if p.CanCollide
				then Enum.CollisionFidelity.PreciseConvexDecomposition
				else Enum.CollisionFidelity.Box
			p.RenderFidelity = if info.render_fidelity == "Precise"
				then Enum.RenderFidelity.Precise
				else Enum.RenderFidelity.Automatic
		end)
	end
	if info.group then
		local g = model:FindFirstChild(info.group)
		if not g then
			g = Instance.new("Model")
			g.Name = info.group
			g.Parent = model
		end
		p.Parent = g
	end
	if info.rename then
		p.Name = info.rename
	end
	if not hinged[name] and not info.skinned and not info.weld_to then
		local w = mark(Instance.new("WeldConstraint"))
		w.Name = "Weld_" .. p.Name
		w.Part0 = primary
		w.Part1 = p
		w.Parent = p
	end
end

-- Secondary welds (e.g. separate transparent glass panes welded to their hinged door leaf)
for name, info in M.parts do
	if info.weld_to then
		local p = parts[name]
		local host = parts[info.weld_to] or primary
		if p and host then
			p.Massless = true
			p.Anchored = host.Anchored
			local w = mark(Instance.new("WeldConstraint"))
			w.Name = "Weld_" .. p.Name
			w.Part0 = host
			w.Part1 = p
			w.Parent = p
		end
	end
end

-- Attachments
local socketsByName = {}
for _, s in M.sockets do
	socketsByName[s.name] = s
	if s.hinge_only then
		continue
	end
	local host = (s.parent and parts[s.parent]) or primary
	local a = mark(Instance.new("Attachment"))
	a.Name = s.name
	a.CFrame = host.CFrame:ToObjectSpace(frameOf(s))
	a.Parent = host
	if s.emitter then
		local pe = mark(Instance.new("ParticleEmitter"))
		pe.Name = "Splash"
		pe.Enabled = true
		pe.Rate = 0
		pe.Texture = "rbxassetid://241576804"
		pe.Color = ColorSequence.new(Color3.fromRGB(238, 249, 255), Color3.fromRGB(205, 235, 250))
		pe.Lifetime = NumberRange.new(0.45, 0.85)
		pe.Speed = NumberRange.new(8, 14)
		pe.SpreadAngle = Vector2.new(18, 24)
		pe.Acceleration = Vector3.new(0, -28, 0)
		pe.Drag = 2.2
		pe.LightInfluence = 0.25
		pe.Size = NumberSequence.new({
			NumberSequenceKeypoint.new(0, 0.55),
			NumberSequenceKeypoint.new(0.45, 1.45),
			NumberSequenceKeypoint.new(1, 2.6),
		})
		pe.Transparency = NumberSequence.new({
			NumberSequenceKeypoint.new(0, 0.30),
			NumberSequenceKeypoint.new(0.5, 0.58),
			NumberSequenceKeypoint.new(1, 1.0),
		})
		pe.Parent = a
	end
end

-- Seats (empty marks the cushion surface; the seat part sits just below it)
for _, s in M.seats do
	local seat = mark(Instance.new(if s.driver then "VehicleSeat" else "Seat"))
	seat.Name = if s.driver then "VehicleSeat" else "Seat_" .. s.name
	seat.Size = v3(s.size)
	seat.CFrame = frameOf(s) * CFrame.new(0, -s.size[2] / 2, 0)
	seat.Transparency = 1
	seat.CanCollide = false
	seat.CanTouch = true
	seat.CanQuery = false
	seat.Massless = true
	seat.Anchored = true
	if s.driver then
		seat.MaxSpeed = M.attributes.MaxSpeed or 30
		seat.HeadsUpDisplay = false
	end
	seat.Parent = model
	local w = mark(Instance.new("WeldConstraint"))
	w.Part0 = primary
	w.Part1 = seat
	w.Parent = seat
end

-- Servos (HingeConstraints in model.Servos, names match BoatService)
local isBoat = table.find(M.tags, "Boat") ~= nil
local boatUp = if M.primary and M.primary.up then best:VectorToWorldSpace(v3(M.primary.up)) else Vector3.yAxis
local servos = model:FindFirstChild("Servos")
if not servos then
	servos = Instance.new("Folder")
	servos.Name = "Servos"
	servos.Parent = model
end
for _, h in M.hinges do
	local s = socketsByName[h.socket]
	local p0 = if h.part0 == "@primary" then primary else parts[h.part0]
	local p1 = parts[h.part1]
	if not (s and p0 and p1) then
		warn("[sclib] skipped hinge " .. h.name)
		continue
	end
	-- BoatService drives Motor.TargetAngle = -Seat.Steer * MotorMaxAngle; enforce -Y hinge axis so right steer swings prop starboard
	local invertMotorAxis = isBoat and h.name == "Motor" and best:VectorToWorldSpace(v3(s.up)):Dot(boatUp) > 0
	local cf = hingeFrame(s, invertMotorAxis)
	local a0 = mark(Instance.new("Attachment"))
	a0.Name = h.name .. "Att0"
	a0.CFrame = p0.CFrame:ToObjectSpace(cf)
	a0.Parent = p0
	local a1 = mark(Instance.new("Attachment"))
	a1.Name = h.name .. "Att1"
	a1.CFrame = p1.CFrame:ToObjectSpace(cf)
	a1.Parent = p1
	local hc = mark(Instance.new("HingeConstraint"))
	hc.Name = h.name
	hc.Attachment0 = a0
	hc.Attachment1 = a1
	if h.actuator == "Motor" then
		hc.ActuatorType = Enum.ActuatorType.Motor
		hc.MotorMaxTorque = h.torque or 1e6
		hc.MotorMaxAcceleration = math.huge
	else
		hc.ActuatorType = Enum.ActuatorType.Servo
		hc.ServoMaxTorque = h.torque or 1e6
		hc.AngularSpeed = h.speed or 4
	end
	if h.lower then
		hc.LimitsEnabled = true
		hc.LowerAngle = h.lower
		hc.UpperAngle = h.upper
	end
	hc.Parent = servos
end

-- Sectional Overhead Bay Doors (rigid-chord track kinematics, KeyframeSequences & live Roblox Studio controller)
local BAY_DOOR_CONTROLLER_SRC = [===[
--!nocheck
-- Velum Forge Sectional Overhead Bay Door Runtime Controller
-- Drives Bone_Panel_01..0N on both Frame & Glass skinned MeshParts via exact rigid-chord track kinematics.
local RunService = game:GetService("RunService")

local cfg = script.Parent
local bayFolder = cfg and cfg.Parent
local model = bayFolder and bayFolder.Parent
if not (cfg and model and model:IsA("Model")) then
	return
end

local panelCount = math.max(2, tonumber(cfg:GetAttribute("PanelCount")) or 5)
local panelH = tonumber(cfg:GetAttribute("PanelHeightStuds")) or 2.5
local rElbow = math.max(0.25, tonumber(cfg:GetAttribute("RElbowStuds")) or 1.6)
local lVert = tonumber(cfg:GetAttribute("LVertStuds")) or (panelH * panelCount)
local lArc = 0.5 * math.pi * rElbow
local dMax = tonumber(cfg:GetAttribute("DMaxStuds")) or (lVert + lArc + 0.48)
local animDuration = math.max(0.4, tonumber(cfg:GetAttribute("AnimDuration")) or 2.6)

local frameName = tostring(cfg:GetAttribute("FrameMesh") or "")
local glassName = tostring(cfg:GetAttribute("GlassMesh") or "")
local armName = tostring(cfg:GetAttribute("ArmatureName") or "")

local function evalTrackLocal(s)
	if s < 0 then
		s = 0
	end
	if s <= lVert then
		return 0, s
	elseif s <= lVert + lArc then
		local theta = (s - lVert) / rElbow
		return -rElbow * (1 - math.cos(theta)), lVert + rElbow * math.sin(theta)
	else
		local u = s - (lVert + lArc)
		return -rElbow - u, lVert + rElbow
	end
end

local function solvePanels(openFrac)
	local frac = math.clamp(openFrac, 0, 1)
	local sCur = frac * dMax
	local states = table.create(panelCount)
	for i = 1, panelCount do
		local yb, zb = evalTrackLocal(sCur)
		local lo = sCur + panelH
		local hi = sCur + panelH * 1.6
		while true do
			local yt, zt = evalTrackLocal(hi)
			if math.sqrt((yt - yb) ^ 2 + (zt - zb) ^ 2) >= panelH then
				break
			end
			hi += panelH * 0.5
		end
		for _ = 1, 36 do
			local mid = 0.5 * (lo + hi)
			local ym, zm = evalTrackLocal(mid)
			if math.sqrt((ym - yb) ^ 2 + (zm - zb) ^ 2) < panelH then
				lo = mid
			else
				hi = mid
			end
		end
		local sTop = 0.5 * (lo + hi)
		local yt, zt = evalTrackLocal(sTop)
		local dy = yt - yb
		local dz = zt - zb
		local pitch = math.atan2(-dy, dz)
		states[i] = {
			yBot = yb,
			zBot = zb,
			pitch = pitch,
		}
		sCur = sTop
	end
	return states
end

local function getTrackFrame()
	local relCF = cfg:GetAttribute("TrackFrameRelPrimary")
	local prim = model.PrimaryPart
	if typeof(relCF) == "CFrame" and prim then
		return prim.CFrame * relCF
	end
	local orig = cfg:GetAttribute("TrackOriginWorld")
	local rightV = cfg:GetAttribute("TrackRightWorld")
	local upV = cfg:GetAttribute("TrackUpWorld")
	if typeof(orig) == "Vector3" and typeof(rightV) == "Vector3" and typeof(upV) == "Vector3" then
		return CFrame.fromMatrix(orig, rightV.Unit, upV.Unit)
	end
	return CFrame.identity
end

-- Collect all Bone_Panel_01..0N instances belonging to this bay door (supports unified & split skeletons)
local function collectPanelBones()
	local hostSet = {}
	for _, d in model:GetDescendants() do
		if d.Name == frameName or d.Name == glassName or (armName ~= "" and d.Name == armName) then
			hostSet[d] = true
		end
	end
	local byIdx = {}
	for i = 1, panelCount do
		byIdx[i] = {}
	end
	local foundAny = false
	for host in hostSet do
		for _, d in host:GetDescendants() do
			if d:IsA("Bone") then
				local numStr = string.match(d.Name, "^Bone_Panel_(%d+)$")
				if numStr then
					local idx = tonumber(numStr)
					if idx and idx >= 1 and idx <= panelCount then
						table.insert(byIdx[idx], d)
						foundAny = true
					end
				end
			end
		end
	end
	if not foundAny then
		for _, d in model:GetDescendants() do
			if d:IsA("Bone") then
				local numStr = string.match(d.Name, "^Bone_Panel_(%d+)$")
				if numStr then
					local idx = tonumber(numStr)
					if idx and idx >= 1 and idx <= panelCount then
						table.insert(byIdx[idx], d)
					end
				end
			end
		end
	end
	return byIdx
end

local trackFrame = getTrackFrame()
local bonesByPanel = collectPanelBones()
local restRelByBone = {}
for i = 1, panelCount do
	for _, b in bonesByPanel[i] do
		b.Transform = CFrame.identity
	end
end
for i = 1, panelCount do
	for _, b in bonesByPanel[i] do
		restRelByBone[b] = trackFrame:ToObjectSpace(b.WorldCFrame)
	end
end

local promptPart = cfg:FindFirstChild(cfg.Name .. "_PromptPart") or model:FindFirstChild(cfg.Name .. "_PromptPart", true)
local prompt = promptPart and promptPart:FindFirstChildWhichIsA("ProximityPrompt")
local collider = cfg:FindFirstChild(cfg.Name .. "_Collider") or model:FindFirstChild(cfg.Name .. "_Collider", true)

local currentFrac = math.clamp(tonumber(cfg:GetAttribute("OpenFraction")) or 0, 0, 1)
local startFrac = currentFrac
local targetFrac = math.clamp(tonumber(cfg:GetAttribute("TargetOpenFraction")) or (if cfg:GetAttribute("IsOpen") then 1 else 0), 0, 1)
local animElapsed = 0
local animSpan = 0

local function setTarget(newTarget)
	local clamped = math.clamp(newTarget, 0, 1)
	if math.abs(clamped - targetFrac) <= 1e-4 then
		return
	end
	startFrac = currentFrac
	targetFrac = clamped
	animElapsed = 0
	animSpan = math.max(0.15, math.abs(targetFrac - startFrac) * animDuration)
	if prompt then
		prompt.ActionText = if targetFrac >= 0.5 then "Close Bay Door" else "Open Bay Door"
	end
end

local function applyPose(frac)
	local states = solvePanels(frac)
	for i = 1, panelCount do
		local st = states[i]
		local deltaTrack = CFrame.new(0, st.zBot, -st.yBot)
			* CFrame.Angles(st.pitch, 0, 0)
			* CFrame.new(0, -(i - 1) * panelH, 0)
		for _, b in bonesByPanel[i] do
			local restRel = restRelByBone[b]
			if restRel then
				b.Transform = restRel:Inverse() * deltaTrack * restRel
			end
		end
	end
	if collider and collider:IsA("BasePart") then
		collider.CanCollide = frac < 0.25
		collider.CanQuery = collider.CanCollide
	end
	if prompt then
		prompt.ActionText = if targetFrac >= 0.5 then "Close Bay Door" else "Open Bay Door"
	end
end

applyPose(currentFrac)

if prompt then
	prompt.Triggered:Connect(function()
		local nextOpen = not (targetFrac >= 0.5)
		cfg:SetAttribute("IsOpen", nextOpen)
		cfg:SetAttribute("TargetOpenFraction", if nextOpen then 1 else 0)
		setTarget(if nextOpen then 1 else 0)
	end)
end

cfg:GetAttributeChangedSignal("IsOpen"):Connect(function()
	local isOpen = cfg:GetAttribute("IsOpen") == true
	local nextT = if isOpen then 1 else 0
	if math.abs((tonumber(cfg:GetAttribute("TargetOpenFraction")) or 0) - nextT) > 1e-4 then
		cfg:SetAttribute("TargetOpenFraction", nextT)
	end
	setTarget(nextT)
end)

cfg:GetAttributeChangedSignal("TargetOpenFraction"):Connect(function()
	local v = tonumber(cfg:GetAttribute("TargetOpenFraction"))
	if v ~= nil then
		setTarget(v)
	end
end)

RunService.Heartbeat:Connect(function(dt)
	if math.abs(currentFrac - targetFrac) <= 1e-4 then
		return
	end
	animElapsed += dt
	local t = if animSpan > 1e-4 then math.clamp(animElapsed / animSpan, 0, 1) else 1
	local eased = t * t * (3 - 2 * t)
	currentFrac = startFrac + (targetFrac - startFrac) * eased
	if t >= 1 then
		currentFrac = targetFrac
	end
	cfg:SetAttribute("OpenFraction", currentFrac)
	applyPose(currentFrac)
end)
]===]

local function _evalBayTrack(s, lVert, rElbow)
	local lArc = 0.5 * math.pi * rElbow
	if s < 0 then
		s = 0
	end
	if s <= lVert then
		return 0, s
	elseif s <= lVert + lArc then
		local theta = (s - lVert) / rElbow
		return -rElbow * (1 - math.cos(theta)), lVert + rElbow * math.sin(theta)
	else
		local u = s - (lVert + lArc)
		return -rElbow - u, lVert + rElbow
	end
end

local function _solveBayPanels(openFrac, panelCount, panelH, lVert, rElbow, dMax)
	local sCur = math.clamp(openFrac, 0, 1) * dMax
	local out = table.create(panelCount)
	for i = 1, panelCount do
		local yb, zb = _evalBayTrack(sCur, lVert, rElbow)
		local lo = sCur + panelH
		local hi = sCur + panelH * 1.6
		while true do
			local yt, zt = _evalBayTrack(hi, lVert, rElbow)
			if math.sqrt((yt - yb) ^ 2 + (zt - zb) ^ 2) >= panelH then
				break
			end
			hi += panelH * 0.5
		end
		for _ = 1, 36 do
			local mid = 0.5 * (lo + hi)
			local ym, zm = _evalBayTrack(mid, lVert, rElbow)
			if math.sqrt((ym - yb) ^ 2 + (zm - zb) ^ 2) < panelH then
				lo = mid
			else
				hi = mid
			end
		end
		local sTop = 0.5 * (lo + hi)
		local yt, zt = _evalBayTrack(sTop, lVert, rElbow)
		out[i] = { yBot = yb, zBot = zb, pitch = math.atan2(-(yt - yb), zt - zb) }
		sCur = sTop
	end
	return out
end

local bayDoorCount = 0
if M.bay_doors and #M.bay_doors > 0 then
	local bayFolder = model:FindFirstChild("BayDoors")
	if not bayFolder then
		bayFolder = mark(Instance.new("Folder"))
		bayFolder.Name = "BayDoors"
		bayFolder.Parent = model
	end
	-- Ensure an AnimationController + Animator exist on the model for Studio Animation Editor compatibility
	local animCtrl = model:FindFirstChildWhichIsA("AnimationController")
	if not animCtrl then
		animCtrl = mark(Instance.new("AnimationController"))
		animCtrl.Name = "AnimationController"
		animCtrl.Parent = model
	end
	if not animCtrl:FindFirstChildWhichIsA("Animator") then
		local animator = mark(Instance.new("Animator"))
		animator.Parent = animCtrl
	end

	for _, bd in M.bay_doors do
		bayDoorCount += 1
		local bdName = bd.name or ("BayDoor_" .. tostring(bayDoorCount))
		local panelCount = bd.panel_count or 5
		local panelH = (bd.panel_height_studs or 2.5) * bestScale
		local rElbow = (bd.r_elbow_studs or 1.6) * bestScale
		local lVert = (bd.L_vert_studs or bd.door_height_studs or (panelH * panelCount)) * bestScale
		local doorW = (bd.door_width_studs or 12.0) * bestScale
		local doorH = (bd.door_height_studs or (panelH * panelCount)) * bestScale
		local dMax = (bd.d_max_studs or (lVert + 0.5 * math.pi * rElbow + 0.48 * bestScale)) * bestScale

		local trackOriginWorld = if bd.track_origin_studs then toWorld(bd.track_origin_studs) else primary.Position
		local yaw = bd.yaw_rad or 0
		local rightLocal = if bd.track_right_roblox
			then v3(bd.track_right_roblox)
			else Vector3.new(math.cos(yaw), 0, -math.sin(yaw))
		local upLocal = if bd.track_up_roblox then v3(bd.track_up_roblox) else Vector3.yAxis
		local trackRightWorld = best:VectorToWorldSpace(rightLocal).Unit
		local trackUpWorld = best:VectorToWorldSpace(upLocal).Unit
		local trackFrameWorld = CFrame.fromMatrix(trackOriginWorld, trackRightWorld, trackUpWorld)
		local trackFrameRelPrimary = primary.CFrame:ToObjectSpace(trackFrameWorld)

		local cfg = mark(Instance.new("Configuration"))
		cfg.Name = bdName
		cfg:SetAttribute("OpeningName", bd.opening_name or "")
		cfg:SetAttribute("PanelCount", panelCount)
		cfg:SetAttribute("PanelHeightStuds", panelH)
		cfg:SetAttribute("RElbowStuds", rElbow)
		cfg:SetAttribute("LVertStuds", lVert)
		cfg:SetAttribute("ZFloorStuds", (bd.z_floor_studs or 0) * bestScale)
		cfg:SetAttribute("ZBayTopStuds", (bd.z_bay_top_studs or 0) * bestScale)
		cfg:SetAttribute("ZOverheadStuds", (bd.z_overhead_studs or 0) * bestScale)
		cfg:SetAttribute("DoorWidthStuds", doorW)
		cfg:SetAttribute("DoorHeightStuds", doorH)
		cfg:SetAttribute("DMaxStuds", dMax)
		cfg:SetAttribute("YawRad", yaw)
		cfg:SetAttribute("DefaultOpenFraction", bd.open_fraction_default or 0)
		cfg:SetAttribute("ArmatureName", bd.armature or "")
		cfg:SetAttribute("FrameMesh", bd.frame_mesh or "")
		cfg:SetAttribute("GlassMesh", bd.glass_mesh or "")
		cfg:SetAttribute("TrackMesh", bd.track_mesh or "")
		cfg:SetAttribute("TrackOriginWorld", trackOriginWorld)
		cfg:SetAttribute("TrackRightWorld", trackRightWorld)
		cfg:SetAttribute("TrackUpWorld", trackUpWorld)
		cfg:SetAttribute("TrackFrameRelPrimary", trackFrameRelPrimary)
		cfg:SetAttribute("IsOpen", false)
		cfg:SetAttribute("OpenFraction", 0)
		cfg:SetAttribute("TargetOpenFraction", 0)
		cfg:SetAttribute("AnimDuration", 2.6)
		CollectionService:AddTag(cfg, "VelumBayDoor")
		cfg.Parent = bayFolder

		for _, partKey in { bd.frame_mesh, bd.glass_mesh, bd.track_mesh } do
			if partKey and parts[partKey] then
				parts[partKey]:SetAttribute("BayDoorName", cfg.Name)
			end
		end

		-- Reset bay door bones to clean closed rest pose and build Studio KeyframeSequences (Open & Close)
		local sampleBones = {}
		local hostList = {}
		for _, hostName in { bd.frame_mesh, bd.glass_mesh, bd.armature } do
			if hostName and hostName ~= "" then
				local hObj = parts[hostName] or model:FindFirstChild(hostName, true)
				if hObj then
					table.insert(hostList, hObj)
				end
			end
		end
		local function scanBonesUnder(rootObj)
			for _, d in rootObj:GetDescendants() do
				if d:IsA("Bone") then
					local numStr = string.match(d.Name, "^Bone_Panel_(%d+)$")
					if numStr then
						local idx = tonumber(numStr)
						if idx and idx >= 1 and idx <= panelCount then
							d.Transform = CFrame.identity
							if not sampleBones[idx] then
								sampleBones[idx] = trackFrameWorld:ToObjectSpace(d.WorldCFrame)
							end
						end
					end
				end
			end
		end
		for _, hObj in hostList do
			scanBonesUnder(hObj)
		end
		if not next(sampleBones) then
			scanBonesUnder(model)
		end

		local animFolder = mark(Instance.new("Folder"))
		animFolder.Name = "Animations"
		animFolder.Parent = cfg
		for _, clipDef in { { suffix = "Open", reverse = false }, { suffix = "Close", reverse = true } } do
			local kfs = mark(Instance.new("KeyframeSequence"))
			kfs.Name = bdName .. "_" .. clipDef.suffix
			kfs.Loop = false
			kfs.Priority = Enum.AnimationPriority.Action
			local numFrames = 60
			local durationSec = 2.5
			for fIdx = 0, numFrames - 1 do
				local u = fIdx / (numFrames - 1)
				local eased = u * u * (3 - 2 * u)
				local frac = if clipDef.reverse then (1 - eased) else eased
				local kf = Instance.new("Keyframe")
				kf.Time = u * durationSec
				local rootPose = Instance.new("Pose")
				rootPose.Name = "Root"
				rootPose.CFrame = CFrame.identity
				local states = _solveBayPanels(frac, panelCount, panelH, lVert, rElbow, dMax)
				for i = 1, panelCount do
					local st = states[i]
					local deltaTrack = CFrame.new(0, st.zBot, -st.yBot)
						* CFrame.Angles(st.pitch, 0, 0)
						* CFrame.new(0, -(i - 1) * panelH, 0)
					local restRel = sampleBones[i]
					local boneCF = if restRel then (restRel:Inverse() * deltaTrack * restRel) else deltaTrack
					local pPose = Instance.new("Pose")
					pPose.Name = string.format("Bone_Panel_%02d", i)
					pPose.CFrame = boneCF
					pPose.EasingStyle = Enum.PoseEasingStyle.Linear
					pPose.Parent = rootPose
				end
				rootPose.Parent = kf
				kfs:AddKeyframe(kf)
			end
			kfs.Parent = animFolder
		end

		-- Invisible ProximityPrompt anchor centered at the bay opening (works from interior & exterior)
		local promptPart = mark(Instance.new("Part"))
		promptPart.Name = bdName .. "_PromptPart"
		promptPart.Size = Vector3.new(math.max(2, doorW * 0.6), 2, 2)
		promptPart.CFrame = trackFrameWorld * CFrame.new(0, math.min(5.5 * bestScale, doorH * 0.45), 0)
		promptPart.Transparency = 1
		promptPart.CanCollide = false
		promptPart.CanTouch = false
		promptPart.CanQuery = false
		promptPart.CastShadow = false
		promptPart.Massless = true
		promptPart.Anchored = true
		promptPart.Parent = cfg
		local wPrompt = mark(Instance.new("WeldConstraint"))
		wPrompt.Part0 = primary
		wPrompt.Part1 = promptPart
		wPrompt.Parent = promptPart

		local prompt = mark(Instance.new("ProximityPrompt"))
		prompt.Name = "BayDoorPrompt"
		prompt.ActionText = "Open Bay Door"
		prompt.ObjectText = string.gsub(bdName, "_", " ")
		prompt.HoldDuration = 0
		prompt.MaxActivationDistance = 16 * bestScale
		prompt.RequiresLineOfSight = false
		prompt.Parent = promptPart

		-- Dynamic doorway blocker collider (solid when closed, open passage when raised)
		local collider = mark(Instance.new("Part"))
		collider.Name = bdName .. "_Collider"
		collider.Size = Vector3.new(math.max(1, doorW), math.max(1, doorH), math.max(0.4, 0.35 * bestScale))
		collider.CFrame = trackFrameWorld * CFrame.new(0, 0.5 * doorH, -0.1 * bestScale)
		collider.Transparency = 1
		collider.CanCollide = true
		collider.CanTouch = false
		collider.CanQuery = true
		collider.CastShadow = false
		collider.Massless = true
		collider.Anchored = true
		collider.Parent = cfg
		local wCol = mark(Instance.new("WeldConstraint"))
		wCol.Part0 = primary
		wCol.Part1 = collider
		wCol.Parent = collider

		-- Runtime Script driving smooth Bone.Transform open/close animation in Roblox Studio Play/Run
		local ctrl = mark(Instance.new("Script"))
		ctrl.Name = "BayDoorController"
		ctrl.Source = BAY_DOOR_CONTROLLER_SRC
		ctrl.Parent = cfg
	end
end

for k, v in M.attributes do
	model:SetAttribute(k, v)
end
if isBoat then
	if CollectionService:HasTag(model, "Vehicle") then
		CollectionService:RemoveTag(model, "Vehicle")
	end
	pcall(function()
		model.ModelStreamingMode = Enum.ModelStreamingMode.Atomic
	end)
end
for _, t in M.tags do
	CollectionService:AddTag(model, t)
end
model.WorldPivot = primary.CFrame

if recording then
	ChangeHistoryService:FinishRecording(recording, Enum.FinishRecordingOperation.Commit)
end
local partCount = 0
for _ in parts do
	partCount += 1
end
print(
	("[sclib] %s ready: %d parts, %d attachments, %d seats, %d servos, %d bay doors (frame fit error %.3f studs)"):format(
		M.asset,
		partCount,
		#M.sockets,
		#M.seats,
		#M.hinges,
		bayDoorCount,
		bestErr
	)
)

