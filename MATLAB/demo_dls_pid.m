function [trace, summary, fig, plan] = demo_dls_pid()
%DEMO_DLS_PID Run DLS through the DualAxisPID text format with mock feedback.
%   Each simulated command completes before another line is sent. The mock
%   interpolates encoder counts without simulating the motor dynamics.
%   trace contains feedback frames. plan records sent and withheld targets.

    home = [0; 0];
    [homeJacobian, homePen] = ik_jacobian(home);
    settings.jointScale = diag([1, 1/norm(homeJacobian(:, 2))]);
    settings.damping = 0.05;
    settings.maxStepMm = 1;
    settings.toleranceMm = 0.20;
    settings.referenceToleranceMm = 0.001;
    settings.maxCommands = 25;
    settings.maxPlanningSteps = 75;
    settings.framesPerCommand = 4;

    % Nominal v8 geometry, positive simulation signs and aligned CAD zero.
    pinionRadiusMm = 10.5;
    simulationSigns = [1; 1];
    settings.degPerJointUnit = simulationSigns .* rad2deg([1/pinionRadiusMm; 1]);
    settings.degAtCadZero = [0; 0];

    % Values used by the existing sketch. B counts/rev is provisional.
    settings.degPerCount = 360 ./ [360; 1494];
    settings.positionBandDeg = [1; 2];
    targetXY = homePen + [3; 2];

    scenarios = ["Quantized feedback", "With firmware deadband", "Accumulated DLS (deadband)"];
    runs = cell(numel(scenarios), 1);
    outcomes = runs;
    plans = runs;
    for scenario = 1:numel(scenarios)
        [runs{scenario}, outcome, plans{scenario}] = simulate_run( ...
            targetXY, settings, scenario ~= 1, scenario == 3);
        final = runs{scenario}(end, :);
        runs{scenario} = addvars(runs{scenario}, ...
            repmat(scenarios(scenario), height(runs{scenario}), 1), ...
            'Before', 'Frame', 'NewVariableNames', 'Scenario');
        plans{scenario} = addvars(plans{scenario}, ...
            repmat(scenarios(scenario), height(plans{scenario}), 1), ...
            'Before', 'PlanStep', 'NewVariableNames', 'Scenario');
        outcomes{scenario} = table(scenarios(scenario), height(plans{scenario}), final.CommandIndex, ...
            final.Slide_mm, final.PenArm_deg, final.DistanceToTarget_mm, outcome, ...
            'VariableNames', {'Scenario', 'PlanningSteps', 'Commands', 'FinalSlide_mm', ...
            'FinalPenArm_deg', 'FinalError_mm', 'Outcome'});
    end
    trace = vertcat(runs{:});
    plan = vertcat(plans{:});
    summary = vertcat(outcomes{:});
    disp(summary)
    fig = plot_trace(runs, scenarios, homePen, targetXY, settings.toleranceMm);
end

function [trace, outcome, plan] = simulate_run(targetXY, settings, useDeadband, accumulateSteps)
    counts = round(settings.degAtCadZero ./ settings.degPerCount);
    cycles = cell(settings.maxCommands + 1, 1);
    cycles{1} = feedback_frames(counts, 0, '', [NaN; NaN], targetXY, settings);
    feedback = cycles{1};
    qReference = [feedback.Slide_mm; deg2rad(feedback.PenArm_deg)];
    planRows = nan(settings.maxPlanningSteps, 8);
    planStep = 0;
    commandIndex = 0;
    outcome = "Planning step limit";
    while planStep < settings.maxPlanningSteps && commandIndex < settings.maxCommands
        if feedback.DistanceToTarget_mm <= settings.toleranceMm
            outcome = "Reached model tolerance";
            break
        end
        if ~accumulateSteps
            qReference = [feedback.Slide_mm; deg2rad(feedback.PenArm_deg)];
        end
        [J, penXY] = ik_jacobian(qReference);
        errorXY = targetXY - penXY;
        if accumulateSteps && norm(errorXY) <= settings.referenceToleranceMm
            outcome = "Remaining angle gaps within deadband";
            break
        end

        dq = ik_dls_delta(J, errorXY, settings.jointScale, ...
            settings.damping, settings.maxStepMm);
        % Keep the reference across sends so a move on A cannot erase pending B motion.
        qReference = qReference + dq;
        [commandLine, candidateDeg] = pid_target_line( ...
            qReference, settings.degPerJointUnit, settings.degAtCadZero);
        reportedDeg = [feedback.FeedbackA_deg; feedback.FeedbackB_deg];
        gapDeg = candidateDeg - reportedDeg;
        sendCommand = ~accumulateSteps || any(abs(gapDeg) > settings.positionBandDeg);
        planStep = planStep + 1;
        planRows(planStep, :) = [candidateDeg.', reportedDeg.', gapDeg.', sendCommand, NaN];
        if ~sendCommand
            continue
        end

        % The mock consumes the encoded line, just as the firmware does.
        targetDeg = sscanf(commandLine, '%f,%f', [2, 1]);
        goalCounts = round(targetDeg ./ settings.degPerCount);
        if useDeadband
            actualDeg = counts .* settings.degPerCount;
            alreadyInBand = abs(targetDeg - actualDeg) <= settings.positionBandDeg;
            goalCounts(alreadyInBand) = counts(alreadyInBand);
        end

        commandIndex = commandIndex + 1;
        planRows(planStep, 8) = commandIndex;
        fractions = (1:settings.framesPerCommand) / settings.framesPerCommand;
        samples = round(counts + (goalCounts - counts) * fractions);
        rows = feedback_frames(samples, commandIndex, commandLine, targetDeg, targetXY, settings);
        cycles{commandIndex + 1} = rows;
        feedback = rows(end, :);

        if feedback.DistanceToTarget_mm <= settings.toleranceMm
            outcome = "Reached model tolerance";
            break
        end
        if ~accumulateSteps && isequal(goalCounts, counts)
            outcome = "No encoder-count change";
            break
        end
        counts = goalCounts;
    end
    if outcome == "Planning step limit" && commandIndex == settings.maxCommands
        outcome = "Command limit";
    end
    trace = vertcat(cycles{1:commandIndex + 1});
    trace = addvars(trace, (0:height(trace)-1).', 'Before', 'CommandIndex', ...
        'NewVariableNames', 'Frame');
    plan = array2table(planRows(1:planStep, :), 'VariableNames', ...
        {'CandidateA_deg', 'CandidateB_deg', 'FeedbackA_deg', 'FeedbackB_deg', ...
         'GapA_deg', 'GapB_deg', 'Sent', 'CommandIndex'});
    plan.Sent = logical(plan.Sent);
    plan = addvars(plan, (1:planStep).', 'Before', 1, 'NewVariableNames', 'PlanStep');
end

function rows = feedback_frames(countSamples, commandIndex, commandLine, targetDeg, targetXY, settings)
    frameCount = size(countSamples, 2);
    feedbackText = strings(frameCount, 1);
    values = zeros(frameCount, 7);
    for frame = 1:frameCount
        motorDeg = countSamples(:, frame) .* settings.degPerCount;
        feedbackLine = sprintf('%.2f,%.2f\r\n', motorDeg(1), motorDeg(2));
        [q, penXY, receivedDeg] = pid_feedback_pose(feedbackLine, ...
            settings.degPerJointUnit, settings.degAtCadZero);
        feedbackText(frame) = strtrim(string(feedbackLine));
        values(frame, :) = [receivedDeg.', q(1), rad2deg(q(2)), penXY.', norm(targetXY - penXY)];
    end
    rows = array2table(values, 'VariableNames', {'FeedbackA_deg', 'FeedbackB_deg', ...
        'Slide_mm', 'PenArm_deg', 'PenX_mm', 'PenY_mm', 'DistanceToTarget_mm'});
    rows = addvars(rows, repmat(commandIndex, frameCount, 1), ...
        repmat(strtrim(string(commandLine)), frameCount, 1), ...
        repmat(targetDeg(1), frameCount, 1), repmat(targetDeg(2), frameCount, 1), feedbackText, ...
        'Before', 'FeedbackA_deg', 'NewVariableNames', ...
        {'CommandIndex', 'CommandCSV', 'TargetA_deg', 'TargetB_deg', 'FeedbackCSV'});
end

function fig = plot_trace(runs, scenarios, homePen, targetXY, toleranceMm)
    fig = figure('Name', 'Group 2 DLS and DualAxisPID interface simulation', ...
        'Color', 'w', 'Position', [100, 100, 1060, 450]);
    layout = tiledlayout(fig, 1, 2, 'TileSpacing', 'compact', 'Padding', 'compact');
    pathAxes = nexttile(layout);
    errorAxes = nexttile(layout);
    hold(pathAxes, 'on');
    hold(errorAxes, 'on');
    colors = [0.04, 0.37, 0.65; 0.77, 0.31, 0.09; 0.08, 0.51, 0.34];
    for scenario = 1:numel(scenarios)
        run = runs{scenario};
        plot(pathAxes, run.PenX_mm - homePen(1), run.PenY_mm - homePen(2), 'o-', ...
            'Color', colors(scenario, :), 'MarkerSize', 3, 'LineWidth', 1.5, ...
            'DisplayName', scenarios(scenario));
        plot(errorAxes, run.Frame, run.DistanceToTarget_mm, 'o-', ...
            'Color', colors(scenario, :), 'MarkerSize', 3, 'LineWidth', 1.5, ...
            'DisplayName', scenarios(scenario));
    end
    goal = targetXY - homePen;
    plot(pathAxes, goal(1), goal(2), 'kx', 'MarkerSize', 9, 'LineWidth', 1.4, ...
        'DisplayName', 'Pen target');
    axis(pathAxes, 'equal');
    xlim(pathAxes, [-0.25, 3.4]);
    ylim(pathAxes, [-0.25, 2.5]);
    grid(pathAxes, 'on');
    title(pathAxes, 'Trajectory reconstructed from mock feedback');
    xlabel(pathAxes, 'X from home (mm)');
    ylabel(pathAxes, 'Y from home (mm)');
    legend(pathAxes, 'Location', 'southeast');

    yline(errorAxes, toleranceMm, 'k:', 'DisplayName', 'Model tolerance');
    grid(errorAxes, 'on');
    title(errorAxes, 'Distance to the pen target');
    xlabel(errorAxes, 'Simulated feedback frame');
    ylabel(errorAxes, 'Distance (mm)');
    legend(errorAxes, 'Location', 'northeast');
end
